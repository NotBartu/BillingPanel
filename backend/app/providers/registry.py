from app.providers.base import ProviderAdapter
from app.providers.cloudru import CloudRuAdapter
from app.providers.firstvds import FirstVdsAdapter
from app.providers.selectel import SelectelAdapter

_ADAPTERS: dict[str, type] = {
    "selectel": SelectelAdapter,
    "cloudru": CloudRuAdapter,
    "firstvds": FirstVdsAdapter,
}


def get_adapter(provider_slug: str) -> ProviderAdapter | None:
    """Return an adapter for a known provider, None if API sync is unsupported.

    Raises ProviderError when the provider is supported but its credentials are
    not configured.
    """
    adapter_cls = _ADAPTERS.get(provider_slug)
    if adapter_cls is None:
        return None
    return adapter_cls.from_settings()
