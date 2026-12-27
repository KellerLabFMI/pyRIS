"""Which program has a UDP port. On Windows with another program that opens it in the ways that Windows knows."""

import socket
import struct
import subprocess
import sys
import textwrap

import pytest

from pyris.drivers import udp_ports

OTHER = textwrap.dedent("""
    import socket, sys
    how, port = sys.argv[1], int(sys.argv[2])
    s = socket.socket(socket.AF_INET6 if how == "both" else socket.AF_INET, socket.SOCK_DGRAM)
    if how == "both":  # as Qt opens a port, and Trodes with it
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
    if how == "shared":
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(({"both": "::", "here": "127.0.0.1", "elsewhere": "127.0.0.2"}.get(how, ""), port))
    except OSError as error:
        print("refused", flush=True)
    else:
        print("open", flush=True)
        sys.stdin.readline()
        s.setblocking(False)
        try:
            print("got", s.recv(100), flush=True)
        except OSError:
            print("nothing", flush=True)
""")


def rows(of, *entries):
    return struct.pack("<I", len(entries)) + b"".join(of(*e) for e in entries)


def test_the_lists_of_windows():
    v4 = rows(lambda ip, port, pid: socket.inet_aton(ip) + struct.pack(">H2xI", port, 0)[:4] + struct.pack("<I", pid),
              ("0.0.0.0", 53, 1), ("10.0.0.1", 8200, 2), ("192.168.0.2", 8200, 3), ("0.0.0.0", 8200, 4))
    assert udp_ports.owners(v4 + bytes(100), socket.AF_INET, "192.168.0.2", 8200) == [3, 4]
    v6 = rows(lambda ip, port, pid: socket.inet_pton(socket.AF_INET6, ip) + bytes(4) + struct.pack(">H2x", port) + struct.pack("<I", pid),
              ("fe80::1", 8200, 5), ("::", 8200, 6), ("::ffff:192.168.0.2", 8200, 7), ("::", 8201, 8))
    assert udp_ports.owners(v6, socket.AF_INET6, "192.168.0.2", 8200) == [6, 7]
    assert udp_ports.owners(b"", socket.AF_INET, "192.168.0.2", 8200) == []


def test_own_address():
    assert udp_ports.own_address("127.0.0.1", 8100) == "127.0.0.1"


@pytest.fixture
def port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def program(port):
    started = []

    def of(how):
        p = subprocess.Popen([sys.executable, "-c", OTHER, how, str(port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        started.append(p)
        return p, p.stdout.readline().strip()
    yield of
    for p in started:
        p.communicate("\n", timeout=20)


only_windows = pytest.mark.skipif(sys.platform != "win32", reason="Linux refuses the second program by itself")


@only_windows
@pytest.mark.parametrize("how", ["all", "both", "shared", "here"])
def test_another_program_has_it(program, port, how):
    assert udp_ports.program_at("127.0.0.1", port) == ""
    assert program(how)[1] == "open"
    assert udp_ports.program_at("127.0.0.1", port).lower().startswith("python")


@only_windows
def test_at_another_network_card_it_is_free(program, port):
    assert program("elsewhere")[1] == "open" and udp_ports.program_at("127.0.0.1", port) == ""


@only_windows
@pytest.mark.parametrize("how", ["all", "both", "shared", "here"])
def test_a_program_that_comes_later_gets_no_data(program, port, how):
    """Trodes opened while pyRIS listens."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ours, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as unit:
        ours.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        ours.bind(("127.0.0.1", port))
        ours.settimeout(5)
        p, state = program(how)
        print(how, state)
        for k in range(20):
            unit.sendto(bytes([k]), ("127.0.0.1", port))
        assert [ours.recv(10)[0] for _ in range(20)] == list(range(20))
        if state == "open":
            p.stdin.write("\n")
            p.stdin.flush()
            assert p.stdout.readline().strip() == "nothing"
