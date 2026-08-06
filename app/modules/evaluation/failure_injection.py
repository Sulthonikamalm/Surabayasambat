from dataclasses import dataclass


@dataclass
class FailureInjection:
    model_unavailable: bool = False
    timeout: bool = False
    invalid_json: bool = False
    geocoder_failure: bool = False
    duplicate_signal: bool = False

    def active_modes(self) -> list[str]:
        return [name for name, enabled in vars(self).items() if enabled]

