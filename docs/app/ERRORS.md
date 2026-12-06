# Errors

How every part of the application raises, names and reports a failure: HTTP routes, middleware, command-line tools and background processes such as the folder watcher. A new service follows these rules instead of inventing its own.

## 1. One base class

1. Every failure the application raises on purpose is a subclass of `shared.exceptions.errors.AppException`, whether or not it ever becomes an HTTP response.
2. Feature code never raises `HTTPException` (FastAPI or Starlette).
3. A built-in exception (`ValueError`, `RuntimeError`, ...) may be raised only where a library protocol requires it, such as a Pydantic validator, or where an enclosing `try` in the same module translates it into an application class. It never reaches a caller as the reported failure.
4. A foreign exception (database driver, Redis, HTTP client, XML parser, ZIP, `OSError`) is caught at the boundary that knows what it means and re-raised as an application class with `raise ... from exc`, so the cause stays in the log.

## 2. Class shape

Each class declares these as class variables:

| Attribute | Meaning |
|---|---|
| `code` | Stable, machine-readable `UPPER_SNAKE_CASE` name. Part of the public contract. |
| `status_code` | The one HTTP status this failure means. |
| `default_message` | Safe sentence used when the raise site passes no message. |
| `headers` | Optional response headers, for example `WWW-Authenticate` on 401. |

- The status is fixed by the class. It is never assigned on an instance, and strict mypy rejects the assignment because the attributes are `ClassVar`. Information that varies per raise, such as the status a remote server answered, goes in the message or the log, not in `status_code`.
- An instance may carry extra attributes for the log only, such as a machine-readable rejection reason. They are never part of the message.
- Declare `status_code` explicitly. A class that declares none inherits `AppException`'s 500.
- The class name ends in `Exception`. Its one-line docstring says when it is raised.
- An `errors.py` module imports only from `shared.exceptions` and the standard library, never FastAPI or Starlette. The status is a plain integer.

## 3. Codes and statuses

1. **One class, one status.** A class never answers with more than one status. When one situation can end with different statuses, each status gets its own class.
2. **One code, one status.** Every class that uses a given `code` has the same `status_code`. Different classes may share a code when the caller should react the same way, for example a 503 that means "retry later" in every feature; the class name in the log (`error_type`) still says which part failed. A test walks every `AppException` subclass outside the tests and fails if one code has two statuses.
3. **Grouping by inheritance.** A parent class may carry one code and status for a family of failures, and its subclasses inherit both without redeclaring them. Catching the parent then never mixes statuses. A failure with a different code or status derives directly from `AppException`, not from an unrelated parent.
4. **Reuse before adding.** If an existing class already means the same thing, raise it with a specific message instead of adding a new code.
5. **Choosing a status:**

   | Status | Use for |
   |---|---|
   | 400 | The request or uploaded file is malformed or unsafe |
   | 401 | No usable credential |
   | 403 | The caller is known but not allowed |
   | 404 | The named resource does not exist |
   | 409 | The request conflicts with existing state, such as a taken name |
   | 413 | A size or resource limit is exceeded |
   | 422 | Well-formed input that breaks a domain rule |
   | 429 | Rate limited |
   | 500 | Our own failure; nothing partial was kept |
   | 502 | An upstream service answered in a way we cannot use |
   | 503 | A dependency is temporarily unavailable; retrying later can succeed |

## 4. Messages

1. Raise with no arguments when the message never varies; the class's `default_message` is used.
2. Pass a message only to add safe detail, such as which field or which limit.
3. **Below 500 the message is returned to the caller,** so it is public contract. It names the domain's own concepts and limits. It never contains file paths, Python representations, secrets, the caller's raw input, or the text of a foreign exception.
4. **At 500 and above the response always uses `default_message`.** The raise-site message and the chained cause appear only in the log.

## 5. Where classes live

- One `errors.py` per feature package, with classes ordered by the stage that raises them (request, input, domain rules, infrastructure).
- `shared/exceptions/errors.py` holds only `AppException` and classes raised by more than one feature or by shared code.
- No error classes in other modules.

## 6. Handling

**HTTP requests**

- Raise and let the global handler build the response. A route does not catch an application exception to build its own error response. It may catch a specific class when the answer is not the error envelope at all, such as the sign-in callback's redirect.
- Do not log before raising. The handler logs each failure once: `application_rejection` at INFO with the message for statuses below 500, and `application_failure` at ERROR with the traceback for 500 and above.
- A broad `except Exception` that translates foreign errors re-raises application exceptions unchanged (`except AppException: raise`) before it.
- An exception that escapes every handler is answered as 500 `INTERNAL_ERROR`, and its details stay in the log.

**Command-line tools and background processes**

- `main()` catches `AppException`, reports its code and message (printed for a CLI, a log event for a worker), and returns exit code 1. `KeyboardInterrupt` returns 0.
- `main()` catches nothing broader. An unexpected exception ends the process with its traceback.
- An exception that a process never turns into a response still follows sections 2 to 4. Its `status_code` names the category of the failure, the same way it would over HTTP.

## 7. Contract and tests

- Adding or changing a `code`, its status, or a public message below 500 is a contract change: update the error tables in [API.md](../API.md) in the same commit.
- Every class is raised by at least one test that asserts its `code` and status.
- The one-code-one-status test covers every `AppException` subclass outside the tests, so a new feature package is checked once its errors module is imported by the app.

## 8. In this backend

The choices the current packages made under these rules, and how the handlers are wired.

Archive, missing-DEI and `UploadLimitException` derive directly from `AppException`, and only extraction-contract violations share `PackageException` (`INVALID_FILING`). `UploadLimitException` lives in `shared` because both the body-limit middleware and ZIP validation raise it, each with its own limit in the message. The folder watcher has one class per answer that stops it and never turns them into a response, only into the `watcher_stopped` log and exit code 1. Sign-in refusals raise `LoginRejectedException`, which the callback catches and turns into a redirect; its reason goes only to the log.

`configure_exception_handlers` installs handlers for application errors, FastAPI and Starlette HTTP errors, request validation, and unexpected exceptions; the public response model and serializer sit beside it in `shared`. The global application handler calls `app_error_response`, which reads the status from the exception class, logs the failure once, and serializes the public response. The upload body-limit middleware calls the same function because it rejects requests before FastAPI can invoke a handler. The request logging middleware answers an unclassified exception itself (500 `INTERNAL_ERROR`) rather than re-raising it to the server. `/health/db` keeps its readiness response because it returns a status rather than raising an exception.
