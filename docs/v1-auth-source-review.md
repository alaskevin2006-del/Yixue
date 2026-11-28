# 集市认证源码核对

核对日期：2026-11-28。只读取公开源码与许可证；没有读取配置凭证、登录真实服务、发信或复制账号数据。独立实现逸学认证，没有移植集市代码。

## 当前和历史证据

公开仓库：[SysuMirror/SSEMarket-Server](https://github.com/SysuMirror/SSEMarket-Server)，默认 `online`，实取 HEAD `324188b9fa5578ae89d05700a4f41be140f83af5`。

| 源文件 / 修订 | 所见行为 | 对本轮的意义 |
|---|---|---|
| [当前 api/mailSender.go](https://github.com/SysuMirror/SSEMarket-Server/blob/324188b9fa5578ae89d05700a4f41be140f83af5/api/mailSender.go) | `crypto/rand` 六位码；邮箱小写/去空白；Redis 五分钟；SMTP TLS；当前重发逻辑与验证码 TTL 绑定 | 可参考投递与过期模式，不能直接复用五分钟重发限制；逸学使用独立 30 秒冷却与五分钟 TTL |
| [历史 76e7aef / api/mailSender.go](https://github.com/SysuMirror/SSEMarket-Server/blob/76e7aef/api/mailSender.go) | 历史 `math/rand` 按时间播种、输出验证码的日志、邮箱 Redis TTL | 不迁移弱随机、明文码日志或配置；新实现使用 secrets、摘要存储、无码日志 |
| [3e5ff25](https://github.com/SysuMirror/SSEMarket-Server/commit/3e5ff25) | 修正验证码 Redis key 邮箱小写规范化 | 新实现统一规范邮箱并实测大小写 |
| [当前 service/sso_service.go](https://github.com/SysuMirror/SSEMarket-Server/blob/324188b9fa5578ae89d05700a4f41be140f83af5/service/sso_service.go#L417) | `LoginViaUnisso` 调上游 password verify，再按 internal、sse_sub/邮箱定位本地账号并签发自身会话 | 是共享身份链，不是 SMTP 收件验证，不等于学校邮箱密码 |
| [当前 middleware/platform_auth.go](https://github.com/SysuMirror/SSEMarket-Server/blob/324188b9fa5578ae89d05700a4f41be140f83af5/middleware/platform_auth.go) | 平台中转调用 SM2 签名、时间戳、nonce、invoker 鉴权 | 平台 M2M 调用，不是学生登录或邮件投递 |

“企微邮箱”不能据名称推断为企业微信 OAuth。当前找到的邮件代码是 SMTP 投递，SSO 则是单独的身份服务。没有把企业微信 OAuth、学校统一认证或校园邮箱密码校验标记为已实现。

## 本轮认证决定

用户已确认使用当前前端的“中大学生邮箱收验证码登录”。默认域精确为 `mail2.sysu.edu.cn`，不采用域后缀通配；生产配置不允许切换到测试域。隔离验证显式启用 `example.test`，SMTP 只能回环收信，无法外发。

验证码为随机六位，五分钟有效，30 秒重发，最多五次错误、事务内单次消费；新码使旧挑战失效。真实 SMTP 适配器支持 TLS/STARTTLS、环境注入账号；发送失败 503，不返回成功挑战。会话为随机 opaque token 的摘要持久化、HttpOnly/SameSite Cookie，生产 Secure。服务端校验站内回跳，实际回跳由原 React 登录页完成。

这证明邮箱控制权，**不**声明共享集市账号、密码或 UniSSO 会话。校园实投、学校邮箱接收策略及正式发信账号未验。

## 许可边界

[LICENSE](https://github.com/SysuMirror/SSEMarket-Server/blob/324188b9fa5578ae89d05700a4f41be140f83af5/LICENSE) 为 BSD-3-Clause，版权为 2023 Moochen。若未来复制实现，应保留版权、条件与免责声明，不使用作者名背书。本次仅核对行为并独立实现，无源码移植；公开许可也不授予使用集市 SMTP 凭证、SSO client secret 或真实账号数据的权限。
