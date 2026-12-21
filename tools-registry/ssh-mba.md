---
description: ssh-mba系（Mac接続ラッパー）の構成。MacへSSH/scp/rsyncするときに読む。
---
# ssh-mba系

- 実体: bin/ssh-mba、bin/scp-mba、bin/ssh-rsync-mba（＋ssh-connect-proxy.py）。tailnet＋runtime-proxy CONNECT経由でMacへ接続する。
- example-agent固有（agent-local）。鍵はローカルのみ、repoに入れない。
- 注意: Macスリープで切断される。作業中はMac側 caffeinate -dimsu。
- 検証: `test -x ~/workspace/bin/ssh-mba`。実接続確認は用途に応じて。
