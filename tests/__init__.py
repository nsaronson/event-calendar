"""No test may use the real internet: a slow website would hang the whole run."""
import ipaddress
import socket


class RealInternet(BaseException):
    """Not an Exception, so code that carries on after a failed lookup can't hide it."""


_getaddrinfo, _connect = socket.getaddrinfo, socket.socket.connect


def _lookup(host, *args, **kwargs):
    try:
        ipaddress.ip_address(host)  # a plain number needs no lookup
    except ValueError:
        raise RealInternet(f"this test tried to reach {host}; give it a fake answer instead") from None
    return _getaddrinfo(host, *args, **kwargs)


def _no_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        raise RealInternet(f"this test tried to connect to {address}; give it a fake answer instead")
    return _connect(self, address)


socket.getaddrinfo, socket.socket.connect = _lookup, _no_connect
