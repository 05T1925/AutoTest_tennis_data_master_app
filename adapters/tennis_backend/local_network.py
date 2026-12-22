"""Network contract for the dedicated host and its test simulators."""

import json
from pathlib import Path


PLATFORMS = ("android", "ios")
HOST = "127.0.0.1"


class NetworkError(ValueError):
    pass


def local_origin(platform, host, port):
    if platform not in PLATFORMS or host != HOST or type(port) is not int or not 1 <= port <= 65535:
        raise NetworkError("Expected a supported platform and a backend bound to 127.0.0.1 with a valid port.")
    device_host = "10.0.2.2" if platform == "android" else HOST
    return f"http://{device_host}:{port}"


def matching_network(app_repo, network_override, platform):
    override = Path(network_override)
    if not override.is_absolute() or not override.is_file():
        raise NetworkError("Set TENNIS_APP_NETWORK_CONFIG to an absolute file.")

    def endpoint(path):
        network = json.loads(path.read_text(encoding="utf-8-sig"))
        host, port = network["backend"]["host"], network["backend"]["port"]
        origin = local_origin(platform, host, port)
        if network["public"]["apiBaseUrl"] != origin:
            raise NetworkError(f"Expected the {platform} simulator API origin {origin}.")
        return port, origin

    fixture = app_repo / "config/network.json"
    if not fixture.is_file():
        raise NetworkError("Prepare the product checkout's local config/network.json first.")
    local = endpoint(fixture)
    if endpoint(override) != local:
        raise NetworkError("The product and App network configs must agree on port and API origin.")
    return local
