# jp-auto-refresh

每小时自动刷新日本家宽节点名单（VPN Gate 志愿者节点），生成 Mihomo 可用的 `jp.yaml`。

- `scripts/build_jp.py`：拉 VPN Gate 公开清单 → 筛日本 TCP 节点 → ip-api 查 IP 类型分三档
  （`JP-A` 干净住宅 / `JP-B` 住宅但被标 proxy / `JP-P` 筑波公共中继备胎）→ 写 `jp.yaml`
- `.github/workflows/refresh.yml`：每小时跑一次，有变化自动提交，订阅链接永远不变：
  `https://raw.githubusercontent.com/LXM253/jp-auto-refresh/main/jp.yaml`

仓库里只有公开节点数据，不含任何机场订阅或个人凭据。

注意：流量经陌生志愿者节点出口，重要账号、密码、支付不要走这条线；
自动池会换 IP，只适合浏览，碰账号请用客户端里的「账号钉死」组手动选定一个节点全程不换。
