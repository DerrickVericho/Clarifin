import logging

from fastapi import APIRouter




_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/report", tags=["report"])