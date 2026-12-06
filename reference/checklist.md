# Bundle 提交前检查清单

`scripts/validate_bundle.py` 可自动检查其中大部分项；标注 🔍 的需人工确认。

## 项目结构

- [ ] `buildify-bundle-api` 依赖 `scope` 为 `provided`
- [ ] 使用 `maven.compiler.release=21` 而非 `source`/`target`
- [ ] `maven-shade-plugin` 配置了 `ServicesResourceTransformer`
- [ ] `bundle.json` 位于 `src/main/resources` 根目录
- [ ] 每个节点 `icon` 为 `"default.svg"`，或是合法存储名（如 `"DingTalk.svg"`）。本地 `icons/` 有文件时文件名必须与 `icon` 一致；图标也可以只存在于平台上
- [ ] 图标文件放在 Bundle 根目录 `icons/`，未放进 `src/main/resources`、未打进 JAR；`icons/` 下没有无人引用的图片
- [ ] 🔍 发布时已用 `bundle icons` 核对 `bundle.json` 的图标名。缺的才创建：先拿到图（本地文件或 Devicons API，名称完全匹配），再上传，成功后才设置 `icon`。找不到就保持原值，不改回 `default.svg`，并在结束时列出这些节点，方便稍后在控制台补图。已有图标不覆盖，手动改过的值不覆盖，不是自己画的
- [ ] `bundle.json` 的 `bundleName` 为 `命名空间/包名`，两段只含小写字母、数字和 `. _ -`
- [ ] 模块根目录存在 `docs.md`（平台用户使用文档）与 `CHANGELOG.md`；`README.md` 不作为平台文档

## FlowNode

- [ ] 每个 `FlowNode` 标注了 `@FlowNodeDescription(name = "...")`
- [ ] `@FlowNodeDescription.name` 与 `bundle.json` 节点 `name` **完全一致**
      （分组型 `groups[].nodes[]`，扁平型根级 `nodes[]`）
- [ ] `JsonValue` 读字段使用 `path()`，**不使用** `get()`；参数校验不用 `Objects.requireNonNull`
- [ ] 多出口节点在类上用 `@NodeRelations` 声明关系，**未覆盖** `getRelations()`
      （发布时只读注解，覆盖而未声明注解会被拒绝发布）；只有成功 / 失败的节点不写注解
- [ ] `tellNext` 用到的关系名都已在 `@NodeRelations` 中声明，大小写一致
- [ ] 同步路径在 `onMsg` 返回前完成 `tell*`，**没有**再调用 `context.complete()`
      （框架在 `onMsg` 返回时自动收尾；本次 `onMsg` 未调用 `executeBlocking`）
- [ ] 所有异步回调（`sendAsync` / `executeBlocking` / `nodeService().execute()`）在**每条**
      结束路径上都对**入站** `message` 调用了 `complete`；推荐用 `onComplete` 或 `finally` 统一收尾
- [ ] `initialize()`、`onMsg()` 和 `getExecutor()` / `context.schedule()` 的回调里没有
      `Thread.sleep`、带超时的 `poll` 或 `while (true)` / `for (;;)`；阻塞工作在 `context.executeBlocking` 中
- [ ] 触发器对 `createTriggerMessage` 的新消息调用了 `context.complete`，且每条只调一次
      （框架不会自动收尾，也不去重；漏调时触发器的执行次数、QPS、耗时恒为 0，重复调用会重复计数）。
      普通触发器紧接在 `tell*` 之后；特殊触发器可按说明调整位置，但不能省略
- [ ] 含表达式的参数在 `initialize()` 存入 `dynamicParameters`，`onMsg()` 用
      `resolveExpressions` 解析
- [ ] `JsonExpressionInput` 字段直接 `parameters.path(...)` 填入 `dynamicParameters`，
      **未**在服务端多做一次 `JsonValueFactory.fromJson(...asText())`（整字段 `={{msg.name}}` 会抛 `Invalid JSON`）
- [ ] 求值后按实际类型处理：未假定一定是对象；文本节点未直接 `toJson()` 当请求体（会二次转义）
- [ ] 表单默认值和使用文档示例中，表达式写在 JSON 字符串值里（`"name": "={{msg.name}}"`），
      没有不带引号或多包一层引号
- [ ] **非触发器**节点输出放入 payload 的 `output` 字段，不散落在根级
- [ ] 已知错误使用 `FlowNodeException` 结构化，不直接 `throw new RuntimeException(...)` /
      `IllegalArgumentException(...)`
- [ ] `initialize()` 的参数校验用 `Validator`（失败抛 `VALIDATION_ERROR`）；`onMsg` 中不用 `Validator`
- [ ] 接口调用拿到响应但判定失败（HTTP 非 2xx 或业务码非 0）时走 `tellFailure`，用
      `HttpErrors.httpError` / `apiError`（或等价的 `.with("statusCode", ...)` + `.with("body", ...)`）
      带上状态码与**解析后的**响应体（进入 `msg.error.metadata`），错误码带厂商前缀
- [ ] 写入 `error.metadata.body` 前已把 Token、密钥等字段替换为 `***`（`HttpErrors.redact`）
- [ ] `getCredentials(...)` 用 try/catch 处理找不到凭证的情况（会抛异常，不会返回 null）
- [ ] 已知失败（`FlowNodeException`、连接失败 / 超时）日志用 `warn`，未知异常用 `error` 并保留堆栈
- [ ] 代码中出现的每个错误码都写进了使用文档「错误码」一节
- [ ] `destroy()` 中释放所有资源，且实现幂等
- [ ] WebSocket、TCP、数据库等需要自己维持连接的实现：中断调用 `context.markUnavailable(reason, error)`，恢复调用 `context.markAvailable()`，画布才能及时标出不可用。这是 bundle-api 3.4.0 在 `Context` 上仅有的两个新增方法；调用时 `buildify.version` 为 `3.4.0` 及以上。一次 HTTP 请求失败不调用，也不要用 `setStatus` 代替
- [ ] 未使用已移除的旧事件 API：`sendRequestEvent` / `sendResponseEvent`、
      `RequestEvent` / `ResponseEvent`、`onRequestEvent` / `onResponseEvent`
- [ ] 不触发重启的参数在 `onParametersUpdated()` 中用 **newParameters** 重新赋值
      （与 `initialize()` 共用 `applyParameters()`）；未覆写 `isRestartRequired()` 时任意变化都会重启
- [ ] 路由、cron、连接、连接池所用参数在变化时让 `isRestartRequired()` 返回 `true`
- [ ] 对接三方 HTTP API 时：新建包含约 3–8 个常用专用节点（按官方「快速入门 / 常用 API」，含当前需求），以及一个以 `ApiCall` 结尾的通用调用节点。尚未做成专用节点的接口按厂商文档填
      `method` / `path` / `query` / `headers` / `body`，鉴权走凭证，使用文档保留「通用调用」一节。不要只做一个当前节点 + ApiCall，也不要为每个接口都做专用节点。已有包上补节点时只做当前缺的那一个
## 触发器节点

- [ ] 注解同时设置 `isTrigger = true, hasInput = false`
- [ ] `initialize()` 中区分了 `context.isTest()` 测试/生产模式
      （Webhook 等被动触发器两种模式都要注册路由，不强制分支）
- [ ] 发出的**每条消息**（成功、失败、测试）都通过 `context.createTriggerMessage(payload, eventId)` 创建，
      并在该次触发真正结束时 `context.complete` 这条新消息
- [ ] 触发 payload 根级包含 `triggerNodeId`、`eventId`、`workerId`；`eventId` 与
      `createTriggerMessage` 的第二个参数相同（即消息头 `__correlationId`）
- [ ] 触发 payload **未**再包一层 `output`，业务字段直接在根级
- [ ] `destroy()` 中取消了定时任务 / 注销了 HTTP 路由
- [ ] 发消息用 `context.tryTellSuccess` / `tryTellNext`，不用 `tellSuccess`；返回 `false` 时
      丢弃计数（推送型）、跳过本轮（拉取型）、返回 429（Webhook）或 nack（MQ），见 [backpressure.md](backpressure.md)
- [ ] 使用 `TriggerGuard` + 表单 `maxPerSecond`（默认 `0` 不限速），轮询类防重叠（`tryEnter` / `exit`）且每轮条数有上限
- [ ] 🔍 本地缓冲只用有界队列（`ArrayBlockingQueue` 等），没有 `new LinkedBlockingQueue<>()`、
      `ConcurrentLinkedQueue`、`Executors.newFixedThreadPool/newCachedThreadPool`；`destroy()` 中清空缓冲并 `guard.reset()`
- [ ] 使用文档写明了限流行为（丢弃计数 / 429 + `Retry-After`）
- [ ] 按原文验签、且 `WebhookTriggerNode` 的 `authType` 覆盖不了时，才做成独立触发器：`request().body()` 保留原文后再验签，失败按文档直接返回；支持按文档直接写回，以及 eventId = `getRequestId()` 后由 `WebhookResponseNode` 写回。没有用通用 Webhook 模板代替

## 凭证

- [ ] 每个 `CredentialsProvider` 标注了 `@CredentialsDescription(type = "...")`
- [ ] 凭证类型标识为 **PascalCase**（如 `MysqlCredential`），未用全小写 / snake_case / kebab-case
- [ ] `propertiesFile` 为 `credentials/<标识>.json`，文件名与标识**逐字一致**（含大小写）
- [ ] 节点表单 `CredentialSelect` 的 `typeOptions.credentialsType` 与该标识逐字一致，
      **未使用**已废弃的 `credentialsName`
- [ ] `context.getCredentials(...)` 入参为表单 `CredentialSelect` 字段的 `name`，
      **未误用**凭证类型标识
- [ ] `TestButton` 配置在 `typeOptions.invokeMethod` 内，**不在** `typeOptions` 根级
- [ ] 测试连接的 `invokeMethod.method` 值为 `"test"`，实现中用 `request.isTestConnection()` 判断
- [ ] `invokeMethod.credentialsType`（provider=credentials 时）与凭证标识一致
- [ ] 凭证 JSON 的 `defaultValue` 与代码里的回落值对齐
      （代码 `getString("region","us-east-1")` → `defaultValue` 也写该值）
- [ ] 🔍 测试连接成功消息含实际连接目标与关键资源数量；失败消息按 HTTP 状态码或网络错误
      **分类提示**，未直接暴露原始异常 `getMessage()`
- [ ] 🔍 凭证字段（密码、Token）未写入日志或消息 payload

## 表单配置

- [ ] 根数组字段名为 `properties`，不是 `parameters`
- [ ] 字段使用 `uiComponent` 属性（**不是** `type`）
- [ ] `defaultValue` 只写有意义的非空默认值，语义为空的字符串省略该键
- [ ] `bundle.json` 的 `parameters` 与各节点 `defaultValue` 保持对齐
- [ ] `required` 写在字段顶层，未塞进 `rules`
- [ ] `loadOptions`：`provider=credentials` 配 `credentialsType`；`provider=bundle` 配
      `credentialsRef`（指向同表单 `CredentialSelect` 的 `name`）且 `dependsOn` 显式写出
      （无依赖写 `[]`）
- [ ] `credentialsRef` 引用的凭证字段名**未**重复写进 `dependsOn`
- [ ] 凡 `Select` 用了 `loadOptions`，同层 `typeOptions` 配了 `allow-create` 与 `clearable`
      （按需 `filterable`），避免远程不可达时无法配置
- [ ] `displayOptions` 只引用同级兄弟字段，条件值为数组
- [ ] `CodeEditor` 存证书 / 纯文本时设了 `"enableExpression": false`（组件自身属性，与顶层 `expression` 无关）
- [ ] 2～5 个互斥短文案用 `Segmented`；选项多、要搜索或远程加载时用 `Select`（`Segmented` 不支持 `loadOptions`）
- [ ] 节点 / 触发器 / Webhook 表单中，可传值字段设了 `expression: true` 与 `droppable: true`
- [ ] 只在 `initialize()` 中读取、未放进 `dynamicParameters` 的字段（超时、cron、时区、路由路径等）
      **未**开 `expression` / `droppable`
- [ ] `CredentialSelect`（访问凭证）未设 `expression`；`credentials/*.json` 也未开表达式
- [ ] 可传值的 `SqlEditor` / `JsonEditor` 同样设了顶层 `expression` 与 `droppable`（能否切换）；未把 `enableExpression` 写到 `CodeEditor` 以外的组件上
- [ ] `CodeEditor` **未**设顶层 `expression` / `droppable`（与编辑器交互冲突），是否按表达式存储只看 `enableExpression`
- [ ] 内容是 JSON 的字段用 `JsonExpressionInput`，未用 `CodeEditor`（`lang: "json"`）
- [ ] 需要人工逐项填写的数组使用 `FixedCollection`（可增删），未用 `JsonEditor` 手写 JSON 数组
- [ ] `FixedCollection` 的 `defaultValue` 包含 `options` 中所有子字段
- [ ] 集合类子字段 `name` 不含父级路径前缀
- [ ] 🔍 `summary` ≤ 10 字

## Node Service RPC（如使用）

- [ ] handler 使用 `@NodeService` / `@NodeServiceMethod`，签名为
      `(NodeServiceContext ctx, JsonValue params)`
- [ ] 多实例服务通过 `@NodeService(nameParameter = "serviceName")` 或
      `registerHandler(serviceName, handler)` 注册实例暴露名
- [ ] `serviceName` 已校验为 `[A-Za-z0-9._-]+`，未含 `:`
- [ ] 配置 `nameParameter` 时，参数缺失或为空会失败，**未**回退到 `@NodeService.value()`
- [ ] 有状态 handler（持连接池 / 客户端 / server 实例）用
      `registerHandler(exposedServiceName, handler)`，未只调用 `registerHandler(handler)`
- [ ] 调用方使用**实例暴露名**：`call("server1", "send")`；跨 Bundle 用
      `call("bundleName:server1", "send")`
- [ ] `execute()` 回调结束后对入站消息 `complete`；`notifyOneWay()` 同样遵守消息生命周期
- [ ] `MethodExecutor` 中只 `call(...)`，未调用任何 `registerHandler(...)`

## SandboxExecutor

- [ ] `destroy()` 中调用了 `executor.close()`

## 资源释放与 ClassLoader 卸载

- [ ] `Router.register()` 的每条路由都在 `destroy()` 中 `unregister()`
- [ ] `schedule()` / `getExecutor().schedule()` 返回的 `ScheduledFuture` 都在 `destroy()` 中
      `cancel(true)`
- [ ] 自建线程 / 线程池在 `destroy()` 或 `BundleActivator.stop()` 中已停止
- [ ] `ThreadLocal` 使用后调用了 `remove()`
- [ ] 静态缓存、单例 Map 在 `BundleActivator.stop()` 中已 `clear()`
- [ ] 数据库连接池、HTTP 客户端等第三方资源已关闭
- [ ] 注册的节点服务 handler 已 `unregisterHandler()`
- [ ] 🔍 已通过控制台待回收接口或 `WeakReference` 单测确认 ClassLoader 可被回收

## SPI 注册

- [ ] 所有 `FlowNode` 已注册到 `META-INF/services/cn.buildify.bundle.api.FlowNode`
- [ ] 所有 `CredentialsProvider` 已注册到
      `META-INF/services/cn.buildify.bundle.api.credentials.CredentialsProvider`
- [ ] 所有 `MethodExecutor` 已注册到 `META-INF/services/cn.buildify.bundle.api.MethodExecutor`
- [ ] `BundleActivator`（若有）已注册
- [ ] SPI 文件每行一个完整类名，UTF-8 编码，无该类型实现时不创建文件
- [ ] `bundle.json` 中无 `credentials` 数组（凭证通过 SPI 自动发现）

## 使用文档 / CHANGELOG

- [ ] `docs.md` 是平台用户使用文档（给用户和编排 Agent）：含适用、凭证、节点一览、每个节点一节、错误码。发布时同步这一份，不同步 `README.md`
- [ ] 节点一览列出全部 `name`（编排用）、类型、何时使用
- [ ] 每个节点一节标题是 `name`；有何时使用、参数表（字段名与表单一致、标明表达式）、输出 JSON 与下游引用路径、Success / Failure
- [ ] 普通节点成功数据在 `output`；触发器 / Webhook payload 在根级，并写 `triggerNodeId` / `eventId` / `workerId`
- [ ] 凭证类型标识与 `@CredentialsDescription(type)` 逐字一致；不需要凭证则写明
- [ ] 含「错误码」一节，覆盖代码中出现的全部错误码（含义 + 排查建议）
- [ ] 未写入项目结构、构建命令、依赖表格、ClassLoader、SPI 等开发内容
- [ ] 🔍 使用文档与本版本行为一致；用户和 Agent 只靠这一份就能用节点，不必读源码
- [ ] `CHANGELOG.md` 仅一节，标题版本与 `pom.xml` `<version>` 一致，正文为用户可见变更
- [ ] 🔍 CHANGELOG 正文未夹带仓库 / CLI / spec 元信息

## 构建与发布

- [ ] `mvn -q clean package` 通过（必须含 `clean`）
- [ ] 产物 JAR 内含 `bundle.json`、`properties/`、`credentials/`、`META-INF/services/`
- [ ] 上传时 `bundleName` / `-v` / JAR 文件名三者版本一致
- [ ] `bundle upload` 带了 `--release-notes-file`
- [ ] `--overwrite` 仅用于 `-SNAPSHOT` 版本
- [ ] 多把发布密钥时命令带 `--profile`；用户未要求时不改 `[publish].current`
- [ ] 仓库有 `.buildify-workspace` 时，所用密钥的 `tenantId` 与该文件一致
- [ ] `key test` 返回的 `tenantName` 已向用户确认是目标工作空间
- [ ] 软件包已存在（`bundle info`）；新包先 `bundle namespaces`。确认表给出默认命名空间（优先已有）和默认包名，并写明可以修改。用户确认或改完后才 `bundle create`；命名空间不在已有列表里才 `namespace create`。`bundle.json` 的 `bundleName` 与最终的 `命名空间/包名` 一致。确认表同时列出软件名称、软件描述、搜包关键词、能覆盖 / 不覆盖
- [ ] 🔍 软件名称是「官方中文名 + 能力」（2–16 字）；软件描述 40–150 字，按「对接对象（含英文名）→ 按节点列出的动作 → 用于场景 → 不含边界（请用「另一包」）」写，无营销词和实现细节
- [ ] 🔍 搜包用的中文名、英文名、别名、动作、场景都出现在名称或描述里；同一厂商多个包时名称能区分、描述互相用「请用」指向
- [ ] 节点 `label` 是中文短名（不是类名），`summary` ≤ 10 字且不是「待补充」
- [ ] 节点增删或对接范围变化时已 `bundle update --display-name / --summary`，使用文档标题和第一段与软件名称、软件描述一致
- [ ] 仅新建软件包时：找到封面才随 `bundle create --icon` 上传；找不到就不下载默认图，也不传 `--icon`。节点图标在每次发布时核对：先拿到图，再上传，成功后才设置 `icon`；找不到就跳过并在结束时列出
- [ ] `docs.md` 已按本版本更新，并在 `bundle upload` **之前** `bundle doc set --file docs.md`，`bundle doc get` 确认已同步。没有把 `README.md` 传上去

## 源码版本管理

- [ ] Bundle 目录在 git 仓库内且有远程地址；没有时已提示用户提供仓库地址（不阻塞发布）
- [ ] `.gitignore` 含 `target/`、`*.jar` 和 IDE 文件；仓库中没有发布密钥、`~/.buildifyrc` 或凭证明文
- [ ] 🔍 发布的版本对应一次已提交的代码
