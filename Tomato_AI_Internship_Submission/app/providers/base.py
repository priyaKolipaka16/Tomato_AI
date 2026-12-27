class ProviderError(RuntimeError):
    def __init__(self, provider, message, status_code=None, retryable=True):
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable
