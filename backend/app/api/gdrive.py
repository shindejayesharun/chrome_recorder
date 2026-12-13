"""Google Drive setup, folder selection, and connection endpoints."""

import asyncio

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_gdrive_service, get_public_share_service
from app.services.gdrive_service import GoogleDriveService
from app.services.public_share_service import PublicShareService

router = APIRouter(prefix="/api/gdrive", tags=["google-drive"])


class DesktopFolderConfigRequest(BaseModel):
    folder_path: str
    shared_folder_url: str | None = None


class DriveCredentialsRequest(BaseModel):
    client_id: str | None = None
    client_secret: str | None = None
    raw_credentials_json: str | None = None


class DriveFolderSelectRequest(BaseModel):
    folder_id_or_url: str


class DriveFolderCreateRequest(BaseModel):
    folder_name: str


@router.get("/status")
async def gdrive_status(
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
    share: PublicShareService = Depends(get_public_share_service),
) -> dict:
    status = gdrive.get_status()
    status["public_share"] = share.get_status()
    return status


@router.post("/desktop-folder")
async def configure_desktop_folder(
    payload: DesktopFolderConfigRequest,
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return gdrive.configure_desktop_folder(
        folder_path=payload.folder_path,
        shared_folder_url=payload.shared_folder_url,
    )


@router.delete("/desktop-folder")
async def clear_desktop_folder(
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return gdrive.clear_desktop_folder()


@router.post("/credentials")
async def save_gdrive_credentials(
    payload: DriveCredentialsRequest,
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return gdrive.save_oauth_client(
        client_id=payload.client_id,
        client_secret=payload.client_secret,
        raw_credentials_json=payload.raw_credentials_json,
    )


@router.post("/connect")
async def connect_gdrive(
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return await asyncio.to_thread(gdrive.connect_interactive)


@router.post("/disconnect")
async def disconnect_gdrive(
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return gdrive.disconnect()


@router.get("/folders")
async def list_gdrive_folders(
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    folders = await asyncio.to_thread(gdrive.list_folders)
    return {"folders": folders}


@router.post("/folder")
async def select_gdrive_folder(
    payload: DriveFolderSelectRequest,
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return await asyncio.to_thread(gdrive.select_folder, payload.folder_id_or_url)


@router.post("/folder/create")
async def create_gdrive_folder(
    payload: DriveFolderCreateRequest,
    gdrive: GoogleDriveService = Depends(get_gdrive_service),
) -> dict:
    return await asyncio.to_thread(
        gdrive.create_and_select_folder, payload.folder_name
    )
