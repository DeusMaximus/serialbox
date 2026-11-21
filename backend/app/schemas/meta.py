from pydantic import BaseModel


class MetaRead(BaseModel):
    """Instance-level facts a client needs before it can render a form."""

    version: str
    #: The interface languages this build can actually serve — the catalogue tags
    #: a PATCH /settings will accept for `interface_language`, in the backend's
    #: canonical order. Advertised so a client can offer a selector without
    #: hardcoding the list; the frontend's own manifest is held to the same set
    #: by the parity test.
    supported_interface_languages: list[str]
