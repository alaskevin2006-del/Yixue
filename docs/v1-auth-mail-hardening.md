# 学生邮箱与 SMTP 增量验收

2026-11-28，沿用独立 clone 与 `codex/v1-backend`，基于本地 `fd0c05e5cabd31b2ab7b416c624675658a752691`。不增加SSO、账号绑定或供应商SDK。

最终结果：**42 passed in 56.66s**（原有全量 + 新增域/配置/TLS回归）；专项24项通过。前端 TypeScript、Vite build、ESLint 通过，原PDF兼容包的体积提示仍存在。OpenAPI接口契约未改变。

## 改动与证据

| 行为 | 实现 | 验证 |
|---|---|---|
| 发码、验码、会话均使用同一邮箱语法/大小写规范/精确域规则 | [identity.py](../backend/identity.py)、[auth.py](../backend/auth.py) | 真实HTTP：校外域、学校其他域、伪后缀和子域422；混合大小写学生域可正常收码登录 |
| 遗留校外身份不能绕过新规则 | [principal/verify](../backend/auth.py) | 先在隔离域创建会话/挑战，再重启收紧到学生域：旧session401，旧challenge403并消费，未新建该用户 |
| 生产仅精确学生域，测试域不进入生产 | [core.py](../backend/core.py) | 配置子进程验证生产默认域；显式生产测试域启动失败；现有合成环境继续通过 |
| 登录页明确学生域，拒绝信息可见 | [Login.tsx](../frontend/src/pages/Login.tsx) | 两个真实浏览器视口先输入校外邮箱，见友好错误且没有验证码输入，再继续原真实投稿链 |
| 隐式TLS和STARTTLS均验证CA与主机名；认证发生在TLS之后 | [mail.send_code](../backend/mail.py) | 配置测试检查 CERT_REQUIRED/check_hostname；真实回环SMTP分别验证信任成功、未信任CA拒绝、主机名不符拒绝；拒绝时收件数为零 |
| 生产SMTP缺失/占位配置、无效From、非法端口、明文TLS、单边认证失败 | [MailConfig.from_env](../backend/mail.py) | 参数化配置回归；启动使用同一验证器，失败不会假报投递成功 |
| 无认证relay需显式批准声明 | [MailConfig.from_env](../backend/mail.py) | 两项认证字段同时为空且 APPROVED_RELAY=true 才允许；单边认证即使relay=true也失败 |
| 离线配置诊断不泄漏身份/凭证、不联系网络 | [mail.diagnose/CLI](../backend/mail.py) | 子进程诊断通过/失败返回值；输出不含host、From、用户名、随机测试secret；代码没有DNS、连接或发送步骤 |

测试源：[test_auth_hardening.py](../tests/v1/test_auth_hardening.py)。先新增回归并实跑，原实现出现16项失败（旧session仍可用以及缺少新配置验证模块），随后修复。TLS测试证书和私钥仅在临时目录生成；测试专用CA仅加载到测试客户端SSLContext，未修改系统CA、未关闭证书校验。

日志：[专项](evidence/auth-hardening-tests.log)、[最终全量](evidence/auth-hardening-full-tests.log)、[前端typecheck/build/lint](evidence/auth-hardening-frontend.log)。配置接通命令见 [README](../backend/README.md#发件配置最短接通路径)。原本地100并发读基准在全量测试中复跑，仍不代表生产容量。

## 未核验

没有正式SMTP配置、发件账号授权、发件域DNS配置、校园投递/退信或生产CA链实测。没有连接外部邮件服务、发送真实校园邮件、使用学生邮箱密码、推送或部署。当前只能证明隔离SMTP/TLS行为、配置校验和真实前端联调通过；离线诊断成功不等于投递成功。
