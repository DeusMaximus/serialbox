"""Instance identity, assembled once for both wrappers (rule 16).

REST's `GET /meta` and MCP's `get_meta` are both thin wrappers over this, so the
two surfaces are one function apart from their transports.
"""

from app import __version__
from app.schemas.meta import MetaRead
from app.services import instance_settings


async def instance_meta() -> MetaRead:
    return MetaRead(
        version=__version__,
        supported_interface_languages=list(instance_settings.SUPPORTED_INTERFACE_LANGUAGES),
    )
