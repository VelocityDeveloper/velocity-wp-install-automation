"""Proteksi: user selain root lewat sudo dengan SSH_CLIENT terbawa; node VPS tetap dikecualikan. python3 tests/test_firewall_sudo.py"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'services'))
import installer_status as ist  # noqa: E402

remote = []
ist.perintah_server = lambda srv, key, r, *o: remote.append(r) or ['true']
ist.subprocess = type('S', (), {'run': staticmethod(lambda *a, **k: subprocess.CompletedProcess(a, 0, '{}', '')),
                                'TimeoutExpired': subprocess.TimeoutExpired})
for user in ('root', 'ubuntu'):
    ist._firewall_satu({'host': 'h', 'name': 'n', 'user': user}, 'k', '', {'aksi': 'ringkas'})
assert 'sudo' not in remote[0]
assert 'sudo -n env SSH_CLIENT="$SSH_CLIENT" python3 -' in remote[1]

ist.server_dipantau = lambda: [{'host': j, 'jenis': j} for j in ('hosting', 'lokal', 'backup', 'vps', 'internal')]
assert [s['jenis'] for s in ist._server_proteksi()] == ['hosting', 'lokal', 'backup', 'internal']
print('ok')
