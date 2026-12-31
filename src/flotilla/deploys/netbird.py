"""NetBird: install the client, join with a setup key (Linux), keep the pinned
version and the daemon's environment.

A new or rebuilt machine needs ``netbird.setup_key`` (an aside:// reference) in
its settings, and passwordless sudo for the install. A version or environment
change restarts NetBird, which cuts the links to that host for some seconds.
"""

import json
import shlex

from pyinfra.operations import files

from flotilla.deploys.common import bundle, fact, fail, sh

ENV_FILE = "/etc/sysconfig/netbird"

b = bundle()
home = b["home"]
key_file = b["data"].get("setup_key_file")
version = b["data"].get("version")
env = b["data"].get("env") or {}
connected = bool(fact("netbird status | grep -E '^Signal: Connected'"))


def detached(script: str) -> str:
    """Run as root outside this SSH session, which may ride on NetBird."""
    return ("sudo -n systemd-run --quiet --wait --collect "
            f"--unit=flotilla-netbird sh -c {shlex.quote('set -e; ' + script)}")


if b["os"] == "darwin":
    # The app updates itself; only the settings are managed here.
    if not connected:
        fail("netbird on macOS",
             "install the NetBird app on macOS by hand, then sign in")
    elif env.get("NB_ENABLE_PQ_MLKEM") == "true" and not json.loads(
            fact("netbird status --json") or "{}").get("mlkemEnabled"):
        sh("netbird: post-quantum key exchange on",
           "nohup sh -c 'netbird down; netbird up --enable-pq-mlkem' "
           "</dev/null >/dev/null")
elif not connected and not key_file:
    fail("netbird setup key",
         "netbird is not connected; set netbird.setup_key in its settings")
elif not fact("sudo -n true && echo yes"):
    fail("netbird needs sudo", "passwordless sudo is required")
else:
    if env:
        content = "# Managed by flotilla. Changes here are overwritten.\n" + (
            "".join(f"{k}={v}\n" for k, v in sorted(env.items())))
        env_changed = fact(f"sudo -n cat {ENV_FILE}") != content.strip()
    else:
        env_changed = False
    if env_changed:
        sh(f"netbird environment ({', '.join(sorted(env))})",
           f"sudo -n mkdir -p {ENV_FILE.rsplit('/', 1)[0]}; "
           f"printf %s {shlex.quote(content)} | "
           f"sudo -n sh -c 'umask 077; cat > {ENV_FILE}'")

    if not connected:
        tmp = f"{home}/.cache/flotilla-nb-key"
        files.directory(name="dir ~/.cache", path=f"{home}/.cache")
        files.put(name="setup key (temporary)", src=key_file, dest=tmp,
                  mode="600")
        sh("install and join netbird",
           f"command -v netbird >/dev/null || "
           f"curl -fsSL https://pkgs.netbird.io/install.sh | sudo -n sh; "
           f"sudo -n netbird up --setup-key \"$(cat {tmp})\"; rm -f {tmp}")

    installed = fact("dpkg-query -W -f '${Version}' netbird")
    if version and installed != version:
        # Download first: the package script stops NetBird, and with it maybe DNS.
        apt = ("apt-get install -y -q --allow-downgrades "
               f"netbird={shlex.quote(version)}")
        sh(f"netbird {installed or 'none'} -> {version}",
           "sudo -n apt-get update -q >/dev/null; "
           f"sudo -n {apt.replace('install', 'install --download-only', 1)}; "
           + detached(f"DEBIAN_FRONTEND=noninteractive {apt} --no-download"))
    elif env_changed and connected:
        sh("restart netbird", detached("systemctl restart netbird"))

    # Since 0.83 only the profile's owner may read the full status without sudo.
    if (version and installed != version) or fact(
            "sudo -n netbird profile list --show-owner | grep -w unowned"):
        sh("netbird profile owner",
           "for i in 1 2 3 4 5 6 7 8 9 10; do "
           "sudo -n netbird profile claim default --owner \"$(id -un)\" "
           "&& exit 0; sleep 2; done; exit 1")
