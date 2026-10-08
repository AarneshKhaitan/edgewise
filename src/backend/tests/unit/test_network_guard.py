import socket

import pytest

pytestmark = pytest.mark.req("SEC-07", level="foundation")


def test_non_loopback_connection_is_blocked():
    s = socket.socket()
    try:
        with pytest.raises(RuntimeError, match="network guard"):
            s.connect(("93.184.216.34", 80))
    finally:
        s.close()
