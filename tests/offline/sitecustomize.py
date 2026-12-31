"""
No test goes out to the network: a connection or a name outside this computer is
refused, and written down for the test to fail with (tests/conftest.py).

A `sitecustomize`, so that the Python programs a test starts are held to it too:
this folder is put on their PYTHONPATH. Not those started with -I or with an
environment of their own.
"""
import ipaddress
import os
import socket
import traceback

LOG = "IEMOD_TEST_NET_LOG"
_connect, _connect_ex = socket.socket.connect, socket.socket.connect_ex
_getaddrinfo, _sendto = socket.getaddrinfo, socket.socket.sendto


def here(host) -> bool:
    """This computer, by name or by address; any address of a listener too."""
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    if host in (None, "", "localhost"):
        return True
    try:
        found = ipaddress.ip_address(str(host).split("%")[0])
    except ValueError:
        return host == socket.gethostname()
    return found.is_loopback or found.is_unspecified


def refuse(what: str) -> None:
    where = [f"{os.path.basename(f.filename)}:{f.lineno}" for f in traceback.extract_stack()[:-2]
             if "iemod_fetch" in f.filename or f"{os.sep}tests{os.sep}" in f.filename][-3:]
    path = os.environ.get(LOG)
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{what} (from {' > '.join(where) or 'elsewhere'})\n")
    raise OSError(f"no test goes out to the network: {what}")


def _allowed(sock, address) -> None:
    if (sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple)
            and not here(address[0])):
        refuse(f"a connection to {address[0]}:{address[1]}")


def connect(self, address):
    _allowed(self, address)
    return _connect(self, address)


def connect_ex(self, address):
    _allowed(self, address)
    return _connect_ex(self, address)


def sendto(self, data, *rest):
    _allowed(self, rest[-1])
    return _sendto(self, data, *rest)


def getaddrinfo(host, *args, **kwargs):
    if not here(host):
        refuse(f"the address of {host}")
    return _getaddrinfo(host, *args, **kwargs)


def hold() -> None:
    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
    socket.socket.sendto, socket.getaddrinfo = sendto, getaddrinfo


if os.environ.get(LOG):
    hold()
