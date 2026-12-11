"""TASK-104.5: the settings file (``tavern.toml``) as a form, read and written by the GUI's settings screen."""

from fastapi import APIRouter

from agentic_tavern.errors import InvalidRequestError
from agentic_tavern.settings import SettingsError
from agentic_tavern.settings_form import SettingsForm, read_form, save_form

from .deps import ServicesDep
from .schemas import ErrorDetail

router = APIRouter(prefix="/api/settings", responses={400: {"model": ErrorDetail}})


@router.get("")
def get_settings(services: ServicesDep) -> SettingsForm:
    """Every setting the form covers: its value in the file (null: not set), its default, its hint. API keys are
    never sent, only whether one is set. ``problem`` says why the file as it is cannot be used."""
    try:
        return read_form(services.paths)
    except SettingsError as err:
        raise InvalidRequestError(str(err)) from err


@router.put("")
def put_settings(form: SettingsForm, services: ServicesDep) -> SettingsForm:
    """Write the form into the settings file (its comments and the keys the form does not cover stay). Refused, the
    file unchanged, when the settings it would give cannot be used. They apply at once; ``[server]`` at the next
    start. A key left null keeps the stored one; an empty one removes it."""
    try:
        return save_form(services.paths, form)
    except SettingsError as err:
        raise InvalidRequestError(str(err)) from err
