# 本地 HTTPS、扫描与停写备份

适用当前 POSIX/macOS/Linux 后端。所有命令从仓库根运行；生产域名、SMTP、病毒库与服务管理需要运营方另行配置。本轮只运行隔离 localhost。验收与证据见 [运维报告](../docs/v1-operations-acceptance.md)。

## 同源 HTTPS

先构建当前 `frontend/`（生产构建自动禁用 MSW）：

```sh
cd frontend
npm run build
cd ..
```

本机没有全局 npm 时，可在 `frontend/` 工作目录用现有 Node 的绝对路径分别执行 `node_modules/typescript/bin/tsc --noEmit` 与 `node_modules/vite/bin/vite.js build`。不要切换到旧 `frontend-v1`。

启动 [backend/README](../backend/README.md) 中的回环 SMTP sink；App 使用独立目录并限制监听回环地址：

```sh
export YIXUE_ENV=development
export YIXUE_DATA_DIR="$PWD/.local/https-app/data"
export YIXUE_EMAIL_DOMAINS=example.test
export YIXUE_ADMIN_EMAILS=admin@example.test
export YIXUE_SMTP_HOST=127.0.0.1
export YIXUE_SMTP_PORT=1025
export YIXUE_SMTP_MODE=plain
export YIXUE_ORIGINS=https://localhost:8443
.venv/bin/python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --no-access-log
```

另一个终端配置 Caddy。`YIXUE_FRONTEND_DIST` **只能指向构建产物**；数据库、上传、备份、邮件、CA 与源码都必须在其外部。实际测试的数据目录位于 pytest 独立临时目录。

```sh
export YIXUE_LOCAL_ADDRESS=https://localhost:8443
export YIXUE_UPSTREAM=http://127.0.0.1:8000
export YIXUE_FRONTEND_DIST="$PWD/frontend/dist"
export XDG_DATA_HOME="$PWD/.local/https-app/caddy-data"
export XDG_CONFIG_HOME="$PWD/.local/https-app/caddy-config"
.local/tools/caddy/caddy run --config ops/Caddyfile.local
```

Caddy 只监听 127.0.0.1，内部 CA 仅保存在隔离目录，`skip_install_trust` 不安装系统信任。用明确指定的 CA 验证 TLS，不使用 `curl -k`：

```sh
curl --fail --cacert "$XDG_DATA_HOME/caddy/pki/authorities/local/root.crt" \
  https://localhost:8443/healthz
```

健康端点检查 App 与数据库连接，不代表 SMTP 投递、病毒库更新或容量已验收。`/api`、`/api/*`、`/healthz` 单独代理；未知 API 保持 JSON 404，后端停止时返回 JSON 502。页面直链回退到 `index.html`，缺失 assets 返回 404。私有路径和 MSW worker 明确 404。无 HTTP access log，避免记录下载 token。

自动化浏览器只固定这次临时服务的 SPKI，不关闭全局证书验证；HTTPX 另行严格验证 CA 和主机名，并断言未信任 CA 连接失败。手动浏览器没有安装此 CA 时提示不受信任是预期结果。

`Caddyfile.production.example` 是正式域名模板，复用同一路由；它没有本地 `tls internal`。需要批准的 `YIXUE_PUBLIC_DOMAIN`、持久 Caddy 目录、域名解析/防火墙和真实 SMTP 配置后才能正式部署。本轮未申请公网证书、改 DNS 或部署。

## 扫描器接线

安装可信 ClamAV 与生产病毒库后，配置绝对路径：

```sh
export YIXUE_SCANNER="$PWD/ops/scan_file.py"
export YIXUE_CLAMSCAN=/absolute/path/to/clamscan
export YIXUE_CLAMAV_DATABASE=/absolute/path/to/clamav-database
```

包装器只以参数数组启动扫描器，不经 shell、不删除上传。退出 0 为扫描了文件且干净，1 为拒绝，2 为配置/执行失败；App 的任何非零或异常均转为 `failed`，无法绑定资料。空/缺失/损坏病毒库、缺失执行文件、未知退出、零扫描与 25 秒超时均拒绝。引擎超限设置为报警；关闭引擎内部“超时视为干净”，用外部进程超时拒绝。扫描临时目录 owner-only，正常完成或包装器捕获超时后清理；进程被强杀后需按运行用户清理残留。

生产病毒库必须由受控 `freshclam` 更新并监测更新失败/陈旧情况。当前包装器不证明签名新鲜度或覆盖面；本轮**只使用无害自定义 NDB** 验证接线，不可将其作为生产病毒库。完整官方库的加载时间、资源需求及 25 秒时限适配尚需在目标主机验收，不能据此次测试称生产杀毒覆盖完整。

本机 ClamAV 1.5.5 来自官方签名安装包，只解包到 `.local/tools/clamav`，没有系统安装。为离线迁移路径，将复制后的 clamscan 的 rpath 改为 `@executable_path/../lib` 并本地 ad-hoc 重签；原始包保留。该运行副本不能再称 Cisco 原封签名二进制。其库与官方 `etc/certs/clamav.crt` 同目录保留；测试传入 `CVD_CERTS_DIR=<runtime>/etc/certs`。正式标准安装不需这一步。

## 停写备份与新目录恢复

1. 停止所有 App worker、自动重启管理器、维护进程、种子脚本及其他写入者，并等待它们退出。不能只停止 HTTP 入口。
2. 给备份一个尚不存在、位于数据目录之外的路径，执行明确的停写确认：

```sh
.venv/bin/python -m backend.backup backup \
  /absolute/private/data /absolute/private/backups/snapshot-20261201 \
  --writes-stopped
.venv/bin/python -m backend.backup verify \
  /absolute/private/backups/snapshot-20261201
```

App 与 `backend.maintenance` 在导入数据库前持有共享 `.runtime.lock`，上传的事务外文件写入也被进程生命周期覆盖。备份需要排他非阻塞锁；进程仍运行即拒绝，即使带了 `--writes-stopped`。备份期间 App/维护启动也被拒绝。**不要删除锁文件来绕过锁。** 这是参与协议的 POSIX advisory lock，不能阻止不遵守协议的外部 SQLite/文件写入；必须停掉所有这些写入者。

SQLite backup API 生成一致快照，副本独立化为 DELETE 模式并验证完整性/外键；不改变源库模式。复制 App 使用的平铺私有文件（ID、`.part` 和 `.tmp`，含孤立上传与检查残留），生成数据库和附件的字节数/SHA-256 清单，核对资料引用与 ready 上传。拒绝陌生命名、symlink、非普通文件、缺失附件及大小/声明哈希不符。目录 0700、文件 0600；清单最后写入，失败产物不能当成功备份。备份含私人数据与会话哈希，清单只提供完整性校验，不提供加密或对恶意篡改者的签名认证，应放在受控、必要时加密的存储中。

3. 恢复到**新目录**，不覆盖原数据：

```sh
.venv/bin/python -m backend.backup restore \
  /absolute/private/backups/snapshot-20261201 /absolute/private/restored-20261201
```

恢复前验证清单、完整文件集、数据库与附件哈希、引用；已有目标一律拒绝。复制后再次核对。中断时保留 `.restore-in-progress`，App 拒绝启动；不要手动去掉该标记，把失败目录隔离后改用另一个新目录重新恢复。

4. 设置 `YIXUE_DATA_DIR` 指向新目录，以原配置启动 App，再检查 HTTPS health、登录态/可见性、文件实际字节和审计；原目录仍保留供回退。重启原目录写入后，不要将它与恢复目录混合使用。

## 重跑验收

先构建 frontend，准备 Caddy/ClamAV 可执行文件；可通过 `YIXUE_TEST_CADDY`、`YIXUE_TEST_CLAMSCAN` 指定可信的本地安装。然后：

```sh
PYTHONDONTWRITEBYTECODE=1 YIXUE_NODE=/absolute/path/to/node \
  .venv/bin/python -m pytest -q
```

全部测试使用合成数据。没有 Caddy/ClamAV 时相关测试会明确 skip；有 skip 不能声称 HTTPS/真实扫描验收通过。生产模式用例先在开发模式经回环 SMTP 获得待注册凭据，再重启生产 App 实际注册并获得 Secure Cookie；其中生产 SMTP 是不联系的静态配置夹具。不要把这段测试配置当成获准的真实 relay 配置。
