import mywhoosh_api_client
from mywhoosh_api_client.errors import (
    AuthenticationError,
    MyWhooshError,
    SessionBusyError,
    TokenStoreError,
)


def test_version_is_exposed() -> None:
    assert mywhoosh_api_client.__version__ == "0.0.0"


def test_errors_share_one_base() -> None:
    assert issubclass(AuthenticationError, MyWhooshError)
    assert issubclass(SessionBusyError, MyWhooshError)
    assert issubclass(TokenStoreError, MyWhooshError)
