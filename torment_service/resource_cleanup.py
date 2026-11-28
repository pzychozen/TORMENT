"""Checked release for coordinated owners; optional evidence stays optional."""


class ResourceCloseError(RuntimeError):
    def __init__(self, errors, *, released):
        self.errors = tuple(errors)
        self.resources_released = released
        super().__init__('; '.join(f'{name}: {error}' for name, error in self.errors)
                         + ('; handles released' if released else '; release unconfirmed'))


def close_owned(resource, *, checked):
    """Old standalone callers retain their best-effort entry point."""
    method = getattr(resource, 'close_checked', resource.close) if checked else resource.close
    return method()
