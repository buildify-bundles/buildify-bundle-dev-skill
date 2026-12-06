"""scaffold_bundle.py 与 validate_bundle.py 的回归测试。

    python3 -m unittest discover -s tests -v
    RUN_MAVEN=1 python3 -m unittest discover -s tests -v   # 额外执行 mvn package

仅依赖 Python 3.8+ 标准库。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAFFOLD = ROOT / "scripts" / "scaffold_bundle.py"
VALIDATE = ROOT / "scripts" / "validate_bundle.py"
UPDATE_CHECK = ROOT / "scripts" / "update_check.py"

BASE_ARGS = ["--group-id", "com.example", "--artifact-id", "demo",
             "--bundle-name", "example/demo", "--package", "com.example.bundle"]
FULL_ARGS = BASE_ARGS + ["--node", "MyNode", "--trigger", "MyTrigger", "--webhook", "MyHook",
                         "--credential", "MyApiCredential",
                         "--method", "GetTablesExecutor:getTables", "--generic-api", "ApiCall"]

NODES = "src/main/java/com/example/bundle/nodes"
SUPPORT = "src/main/java/com/example/bundle/support"
RES = "src/main/resources"


def run(script: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(script), *args],
                          capture_output=True, text=True, encoding="utf-8")


class ScriptTestCase(unittest.TestCase):
    full: Path

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bundle-skill-test-"))
        cls.full = cls.tmp / "full"
        result = run(SCAFFOLD, "--dir", str(cls.full), *FULL_ARGS)
        assert result.returncode == 0, result.stderr

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def copy_full(self) -> Path:
        dest = Path(tempfile.mkdtemp(dir=self.tmp)) / "project"
        shutil.copytree(self.full, dest)
        return dest

    def validate(self, project: Path, *extra: str) -> subprocess.CompletedProcess:
        return run(VALIDATE, str(project), *extra)


class ScaffoldTest(ScriptTestCase):

    def test_full_scaffold_passes_strict(self):
        result = self.validate(self.full, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("0 ERROR, 0 WARNING", result.stdout)

    def test_minimal_scaffold_passes_strict(self):
        project = self.tmp / "minimal"
        self.assertEqual(run(SCAFFOLD, "--dir", str(project), *BASE_ARGS, "--node", "MyNode")
                         .returncode, 0)
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_scaffold_leaves_no_placeholders(self):
        for path in self.full.rglob("*"):
            if path.is_file():
                self.assertNotIn("{{", path.read_text(encoding="utf-8").replace("={{", "")
                                 .replace("{{ msg", ""), str(path))

    def test_scaffold_does_not_overwrite_without_force(self):
        target = self.full / "README.md"
        original = target.read_text(encoding="utf-8")
        target.write_text("edited", encoding="utf-8")
        try:
            run(SCAFFOLD, "--dir", str(self.full), *FULL_ARGS)
            self.assertEqual(target.read_text(encoding="utf-8"), "edited")
        finally:
            target.write_text(original, encoding="utf-8")

    def test_scaffold_rejects_invalid_arguments(self):
        cases = {
            "generic api without credential": ["--generic-api", "ApiCall"],
            "generic api without ApiCall suffix": ["--credential", "C", "--generic-api", "Http"],
            "no node": ["--credential", "C"],
            "lowercase node": ["--node", "myNode"],
            "duplicate node": ["--node", "A", "--trigger", "A"],
            "bad method spec": ["--node", "A", "--method", "NoColon"],
            "lowercase error prefix": ["--node", "A", "--error-prefix", "ding"],
        }
        for label, extra in cases.items():
            with self.subTest(label):
                result = run(SCAFFOLD, "--dir", str(self.tmp / "rejected"), *BASE_ARGS, *extra)
                self.assertEqual(result.returncode, 1)
                self.assertIn("ERROR", result.stderr)
        self.assertFalse((self.tmp / "rejected").exists())


# (说明, 文件, 原文, 替换为, 期望出现在输出中的片段)
MUTATIONS = [
    ("get() on JsonValue",
     f"{NODES}/MyNode.java", 'parameters.path("timeout").asInt(30);',
     'parameters.get("timeout").asInt();', "JsonValue 读取必须用 path()"),
    ("get() on another JsonValue name",
     f"{NODES}/MyNode.java", "JsonValue parameters = context.resolveExpressions",
     'JsonValue p = payload; p.get("x"); JsonValue parameters = context.resolveExpressions',
     "p.get(...)"),
    ("fromJson on a JsonExpressionInput field",
     f"{NODES}/MyNode.java", '.put("body", parameters.path("body"));',
     '.put("body", JsonValueFactory.fromJson(parameters.path("body").asText("{}")));',
     "不要对节点参数调用 JsonValueFactory.fromJson"),
    ("hot update with old parameters",
     f"{NODES}/MyNode.java", "applyParameters(newParameters);",
     "applyParameters(oldParameters);", "把旧参数传给了更新逻辑"),
    ("hot update left empty",
     f"{NODES}/MyNode.java", "applyParameters(newParameters);", "",
     "onParametersUpdated() 也没有用新参数重新赋值"),
    ("async without complete",
     f"{NODES}/MyNode.java", "context.complete(message);", "", "未调用 context.complete"),
    ("getRelations override",
     f"{NODES}/MyNode.java", "    /** 幂等释放 */",
     "    public java.util.List<cn.buildify.bundle.api.Relation> getRelations() { return null; }\n"
     "    /** 幂等释放 */", "不要覆盖 getRelations()"),
    ("trigger missing eventId",
     f"{NODES}/MyTrigger.java", '.put("eventId", eventId)', "", "根级必须包含 eventId"),
    ("trigger without complete",
     f"{NODES}/MyTrigger.java", "context.complete(triggered);", "",
     "必须 context.complete"),
    ("trigger single-arg createTriggerMessage",
     f"{NODES}/MyTrigger.java", "createTriggerMessage(payload, eventId)",
     "createTriggerMessage(payload)", "必须传两个参数"),
    ("trigger wraps output",
     f"{NODES}/MyTrigger.java", '.put("triggeredAt", System.currentTimeMillis());',
     '.put("output", System.currentTimeMillis());', "禁止再包一层 output"),
    ("trigger without cancel",
     f"{NODES}/MyTrigger.java", "scheduledFuture.cancel(true);", "", "ScheduledFuture.cancel"),
    ("trigger restart ignores cron",
     f"{NODES}/MyTrigger.java", "!newParameters.path(\"cron\").equals(oldParameters.path(\"cron\"))\n"
                                "                || ", "", "cron"),
    ("webhook without unregister",
     f"{NODES}/MyHook.java", "context.getRouter().unregister(route);", "", "unregister"),
    ("getCredentials with type",
     f"{NODES}/ApiCall.java", 'context.getCredentials("credentialsId")',
     'context.getCredentials("MyApiCredential")', "传入的是凭证类型标识"),
    ("api scope not provided",
     "pom.xml", "<scope>provided</scope>", "", "scope 必须为 provided"),
    ("bundle.json name mismatch",
     f"{RES}/bundle.json", '"name": "MyNode"', '"name": "Other"', "未在 bundle.json 中声明"),
    ("SPI missing node",
     f"{RES}/META-INF/services/cn.buildify.bundle.api.FlowNode",
     "com.example.bundle.nodes.MyNode\n", "", "实现类未注册"),
    ("deprecated credentialsName",
     f"{RES}/properties/MyNode.json", '"credentialsType": "MyApiCredential"',
     '"credentialsName": "MyApiCredential"', "credentialsName 已废弃"),
    ("credentialsRef duplicated in dependsOn",
     f"{RES}/properties/MyNode.json", '"dependsOn": []', '"dependsOn": ["credentialsId"]',
     "不要把 'credentialsId' 重复写进 dependsOn"),
    ("unknown MethodExecutor",
     f"{RES}/properties/MyNode.json", '"method": "getTables"', '"method": "nope"',
     "无对应 MethodExecutor"),
]

WARNING_MUTATIONS = [
    ("requireNonNull in node",
     f"{NODES}/MyNode.java", 'String method = parameters.path("method").asText("GET");',
     'String method = java.util.Objects.requireNonNull(parameters.path("method").asText(null));',
     "Objects.requireNonNull"),
    ("expression disabled",
     f"{RES}/properties/MyNode.json", '"expression": true,', "", "expression: true 与 droppable"),
    ("icon missing",
     f"{RES}/bundle.json", '"icon": "default.svg",', "", "缺少 icon"),
    ("icon written as a path",
     f"{RES}/bundle.json", '"icon": "default.svg",', '"icon": "icons/http.svg",', "应为上传后的存储名"),
    ("node icon named like the cover",
     f"{RES}/bundle.json", '"icon": "default.svg",', '"icon": "cover.svg",',
     "与软件包封面同名"),
    ("node missing from usage doc",
     "docs.md", "MyTrigger", "TriggerGone", "未介绍节点 MyTrigger"),
    ("credential type missing from usage doc",
     "docs.md", "`MyApiCredential`", "", "未写明凭证类型 MyApiCredential"),
    ("developer internals in usage doc",
     "docs.md", "## 错误码", "## 开发者说明\n\n## 错误码", "不要写入项目结构"),
    ("placeholder node summary",
     f"{RES}/bundle.json", '"summary": "处理请求"', '"summary": "待补充"', "不要留「待补充」"),
    ("bundleName breaks platform naming",
     f"{RES}/bundle.json", '"bundleName": "example/demo"', '"bundleName": "Example/Demo"', "命名空间/包名"),
    ("init-only field with expression",
     f"{RES}/properties/MyNode.json", '"uiComponent": "InputNumber",',
     '"uiComponent": "InputNumber", "expression": true, "droppable": true,',
     "properties[timeout] 只在 initialize() 中读取"),
    ("trigger cron with expression",
     f"{RES}/properties/MyTrigger.json", '"uiComponent": "Input",',
     '"uiComponent": "Input", "expression": true,', "properties[cron] 只在 initialize() 中读取"),
    ("error code missing from usage doc",
     "docs.md", "`MISSING_HOST`", "", "未说明错误码 MISSING_HOST"),
    ("trigger uses tellSuccess",
     f"{NODES}/MyTrigger.java", "if (context.tryTellSuccess(triggered)) {",
     "context.tellSuccess(triggered);\n                if (triggered != null) {", "请用 context.tryTellSuccess"),
    ("trigger buffers in unbounded queue",
     f"{NODES}/MyTrigger.java", "    private TriggerGuard guard;",
     "    private TriggerGuard guard;\n    private final java.util.concurrent.BlockingQueue<Object> buffer ="
     " new java.util.concurrent.LinkedBlockingQueue<>();", "无界缓冲"),
    ("trigger uses unbounded executor",
     f"{NODES}/MyHook.java", "    private Route route;",
     "    private Route route;\n    private final java.util.concurrent.ExecutorService pool ="
     " java.util.concurrent.Executors.newFixedThreadPool(4);", "无界线程池"),
    ("trigger floods downstream in a loop",
     f"{NODES}/MyTrigger.java", "    private void triggerOnce(Context context) {",
     "    private void drain(Context context) {\n        while (true) {\n"
     "            context.tellSuccess(context.createTriggerMessage(null, \"x\"));\n        }\n    }\n\n"
     "    private void triggerOnce(Context context) {", "while 循环里直接 tell"),
]


EVENT_LOOP_MUTATIONS = [
    ("sleep in onMsg",
     f"{NODES}/MyNode.java",
     'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n            return;',
     'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n            Thread.sleep(50);\n            return;',
     "不能 sleep"),
    ("timed poll in initialize",
     f"{NODES}/MyNode.java",
     "this.httpClient = HttpClient.newBuilder()",
     "new java.util.concurrent.ArrayBlockingQueue<Object>(1).poll(1, java.util.concurrent.TimeUnit.SECONDS);\n"
     "        this.httpClient = HttpClient.newBuilder()",
     "不能 poll"),
    ("infinite loop on getExecutor",
     f"{NODES}/MyTrigger.java",
     "this.scheduledFuture = context.schedule(() -> triggerOnce(context), cron, timezone);",
     "this.scheduledFuture = context.schedule(() -> triggerOnce(context), cron, timezone);\n"
     "        context.getExecutor().schedule(() -> { while (true) { } }, 1, java.util.concurrent.TimeUnit.SECONDS);",
     "死循环"),
    ("sleep inside getExecutor lambda",
     f"{NODES}/MyTrigger.java",
     "this.scheduledFuture = context.schedule(() -> triggerOnce(context), cron, timezone);",
     "this.scheduledFuture = context.getExecutor().schedule(() -> Thread.sleep(10), 1, java.util.concurrent.TimeUnit.SECONDS);",
     "不能 sleep"),
]


class ValidatorMutationTest(ScriptTestCase):

    def mutate(self, rel: str, old: str, new: str) -> Path:
        project = self.copy_full()
        path = project / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture drifted: '{old}' not found in {rel}")
        path.write_text(text.replace(old, new), encoding="utf-8")
        return project

    def test_errors_are_reported(self):
        for label, rel, old, new, expected in MUTATIONS:
            with self.subTest(label):
                result = self.validate(self.mutate(rel, old, new))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(expected, result.stdout)

    def test_event_loop_blocking_is_an_error(self):
        for label, rel, old, new, expected in EVENT_LOOP_MUTATIONS:
            with self.subTest(label):
                result = self.validate(self.mutate(rel, old, new))
                self.assertEqual(result.returncode, 1, result.stdout)
                self.assertIn(expected, result.stdout)
                self.assertIn("context.executeBlocking", result.stdout)

    def test_sleep_inside_execute_blocking_is_allowed(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n            return;',
            'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n'
            '            context.executeBlocking(() -> { Thread.sleep(50); return null; });\n'
            '            return;')
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("事件循环", result.stdout)

    def test_blocking_helper_called_from_on_msg_is_flagged(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            "    /** 幂等释放 */",
            "    private void waitReady() {\n        while (true) {\n            Thread.sleep(10);\n        }\n    }\n\n"
            "    /** 幂等释放 */")
        path = project / NODES / "MyNode.java"
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n            return;',
            'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n            waitReady();\n            return;',
            1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(project)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("不能 sleep", result.stdout)
        self.assertIn("死循环", result.stdout)

    def test_blocking_helper_only_used_by_execute_blocking_is_allowed(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            "    /** 幂等释放 */",
            "    private void waitReady() {\n        while (true) {\n            Thread.sleep(10);\n        }\n    }\n\n"
            "    /** 幂等释放 */")
        path = project / NODES / "MyNode.java"
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n            return;',
            'new FlowNodeException("MISSING_URL", "url 求值结果为空"));\n'
            '            context.executeBlocking(() -> { waitReady(); return null; });\n'
            '            return;',
            1)
        path.write_text(text, encoding="utf-8")
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("事件循环", result.stdout)

    def test_sleeping_method_reference_on_get_executor_is_flagged(self):
        project = self.mutate(
            f"{NODES}/MyTrigger.java",
            "    private void triggerOnce(Context context) {",
            "    private void block() {\n        Thread.sleep(10);\n    }\n\n"
            "    private void triggerOnce(Context context) {")
        path = project / NODES / "MyTrigger.java"
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            "this.scheduledFuture = context.schedule(() -> triggerOnce(context), cron, timezone);",
            "this.scheduledFuture = context.getExecutor().schedule(this::block, 1, java.util.concurrent.TimeUnit.SECONDS);")
        path.write_text(text, encoding="utf-8")
        result = self.validate(project)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("不能 sleep", result.stdout)

    def test_nonblocking_poll_on_event_loop_is_allowed(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            "this.httpClient = HttpClient.newBuilder()",
            "new java.util.concurrent.ArrayBlockingQueue<Object>(1).poll();\n"
            "        this.httpClient = HttpClient.newBuilder()")
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("不能 poll", result.stdout)

    def test_held_connection_without_availability_is_warned(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            "    private HttpClient httpClient;",
            "    private HttpClient httpClient;\n    private java.net.http.WebSocket socket;")
        relaxed = self.validate(project)
        self.assertEqual(relaxed.returncode, 0, relaxed.stdout)
        self.assertIn("需要维持的连接", relaxed.stdout)
        self.assertIn("markUnavailable", relaxed.stdout)
        self.assertEqual(self.validate(project, "--strict").returncode, 1)

    def test_availability_requires_api_340(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            "this.httpClient = HttpClient.newBuilder()",
            'context.markUnavailable("down", null);\n        this.httpClient = HttpClient.newBuilder()')
        result = self.validate(project)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("3.4.0", result.stdout)
        self.assertIn("只新增了这两个方法", result.stdout)
        self.assertIn("要 markAvailable()", result.stdout)

    def test_availability_on_api_340_passes(self):
        project = self.mutate(
            f"{NODES}/MyNode.java",
            "this.httpClient = HttpClient.newBuilder()",
            'context.markUnavailable("down", null);\n'
            '        context.markAvailable();\n'
            '        this.httpClient = HttpClient.newBuilder()')
        pom = project / "pom.xml"
        pom.write_text(pom.read_text(encoding="utf-8").replace(
            "<buildify.version>3.1.0</buildify.version>",
            "<buildify.version>3.4.0</buildify.version>"), encoding="utf-8")
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("需要 buildify-bundle-api 3.4.0", result.stdout)

    def test_warnings_fail_only_in_strict_mode(self):
        for label, rel, old, new, expected in WARNING_MUTATIONS:
            with self.subTest(label):
                project = self.mutate(rel, old, new)
                relaxed = self.validate(project)
                self.assertEqual(relaxed.returncode, 0, relaxed.stdout)
                self.assertIn(expected, relaxed.stdout)
                self.assertEqual(self.validate(project, "--strict").returncode, 1)

    def test_svg_in_resources_is_flagged(self):
        project = self.copy_full()
        (project / RES / "icon.svg").write_text("<svg/>", encoding="utf-8")
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 1)
        self.assertIn("不要把节点图标打进 Bundle", result.stdout)

    def test_icon_files_match_bundle_json(self):
        project = self.copy_full()
        path = project / RES / "bundle.json"
        path.write_text(path.read_text(encoding="utf-8")
                        .replace('"icon": "default.svg"', '"icon": "DingTalk.svg"', 1),
                        encoding="utf-8")
        icons = project / "icons"
        icons.mkdir()
        (icons / "DingTalk.svg").write_text("<svg/>", encoding="utf-8")
        (icons / "cover.svg").write_text("<svg/>", encoding="utf-8")
        self.assertEqual(self.validate(project, "--strict").returncode, 0)

        (icons / "Unused.svg").write_text("<svg/>", encoding="utf-8")
        result = self.validate(project)
        self.assertIn("没有节点引用这个图标", result.stdout)

    def test_custom_icon_without_local_file_is_allowed(self):
        project = self.copy_full()
        path = project / RES / "bundle.json"
        path.write_text(path.read_text(encoding="utf-8")
                        .replace('"icon": "default.svg"', '"icon": "DingTalk.svg"', 1),
                        encoding="utf-8")
        result = self.validate(project, "--strict")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("没有同名文件", result.stdout)
        self.assertNotIn("default.svg", result.stdout)

    def test_trigger_without_any_backpressure_is_flagged(self):
        project = self.copy_full()
        path = project / NODES / "MyHook.java"
        text = path.read_text(encoding="utf-8")
        start = text.index("    private void handleRequest(")
        end = text.index("    private static void tooManyRequests(")
        handler = """    private void handleRequest(Context context, RoutingContext rc) {
        String eventId = UUID.randomUUID().toString();
        JsonValue payload = JsonValueFactory.objectNode()
                .put("triggerNodeId", triggerNodeId)
                .put("eventId", eventId)
                .put("workerId", workerId);
        Message<JsonValue> msg = context.createTriggerMessage(payload, eventId);
        context.tellSuccess(msg);
        context.complete(msg);
        rc.response().statusCode(200).end();
    }

"""
        text = text[:start] + handler + text[end:]
        text = text.replace("this.guard = new TriggerGuard(", "int unused = (")
        text = (text.replace("import com.example.bundle.support.TriggerGuard;\n", "")
                .replace("    private volatile TriggerGuard guard;\n", "")
                .replace("        if (guard != null) {\n            guard.reset();\n            guard = null;\n        }\n", ""))
        path.write_text(text, encoding="utf-8")
        result = self.validate(project)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("没有任何限流或背压判断", result.stdout)

    def test_trigger_guard_generated_only_for_triggers(self):
        self.assertTrue((self.full / SUPPORT / "TriggerGuard.java").is_file())
        project = self.tmp / "no-trigger"
        self.assertEqual(run(SCAFFOLD, "--dir", str(project), *BASE_ARGS, "--node", "MyNode")
                         .returncode, 0)
        self.assertFalse((project / SUPPORT / "TriggerGuard.java").exists())

    def test_map_get_is_not_flagged(self):
        result = self.validate(self.full, "--strict")
        self.assertNotIn("JsonValue 读取必须用 path()", result.stdout)

    def test_code_editor_expression_rules(self):
        project = self.copy_full()
        path = project / RES / "properties" / "MyNode.json"
        text = path.read_text(encoding="utf-8")
        marker = '    {\n      "name": "url"'
        self.assertIn(marker, text)
        fields = """    {
      "name": "script",
      "label": "脚本",
      "uiComponent": "CodeEditor",
      "typeOptions": { "lang": "javascript", "enableExpression": true }
    },
    {
      "name": "certificate",
      "label": "证书",
      "uiComponent": "CodeEditor",
      "typeOptions": { "lang": "text" }
    },
    {
      "name": "switchable",
      "label": "脚本",
      "uiComponent": "CodeEditor",
      "expression": true,
      "droppable": true,
      "typeOptions": { "lang": "javascript" }
    },
    {
      "name": "payload",
      "label": "请求体",
      "uiComponent": "CodeEditor",
      "typeOptions": { "lang": "json" }
    },
    {
      "name": "query",
      "label": "查询",
      "uiComponent": "SqlEditor",
      "typeOptions": { "enableExpression": true }
    },
"""
        path.write_text(text.replace(marker, fields + marker, 1), encoding="utf-8")
        result = self.validate(project)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("properties[script]", result.stdout)
        self.assertIn("properties[certificate] CodeEditor(lang=text) 未显式设置 enableExpression",
                      result.stdout)
        self.assertIn("properties[switchable] CodeEditor 不要设 expression / droppable", result.stdout)
        self.assertIn("properties[payload] CodeEditor(lang=json) 请优先改用 JsonExpressionInput",
                      result.stdout)
        self.assertIn("properties[query] enableExpression 是 CodeEditor 的组件属性", result.stdout)
        self.assertIn("properties[query] 可传值字段应设 expression: true 与 droppable", result.stdout)

    def test_http_error_without_metadata_is_flagged(self):
        project = self.copy_full()
        path = project / SUPPORT / "HttpErrors.java"
        text = path.read_text(encoding="utf-8")
        old = '.with("body"'
        self.assertIn(old, text)
        path.write_text(text.replace(old, '.with("payload"'), encoding="utf-8")
        result = self.validate(project)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("*_HTTP_ERROR", result.stdout)
        self.assertNotIn("*_HTTP_ERROR", self.validate(self.full).stdout)

    def test_init_only_fields_have_no_expression(self):
        result = self.validate(self.full, "--strict")
        self.assertNotIn("只在 initialize() 中读取", result.stdout)
        init_only = {"MyNode": ["timeout"], "ApiCall": ["timeout"],
                     "MyTrigger": ["cron", "timezone"], "MyHook": ["path", "timeout"]}
        for form, names in init_only.items():
            text = (self.full / RES / "properties" / f"{form}.json").read_text(encoding="utf-8")
            for name in names:
                marker = f'"name": "{name}",'
                self.assertIn(marker, text, f"{form}.{name}")
                block = text.split(marker, 1)[1].split("}", 1)[0]
                self.assertNotIn('"expression"', block, f"{form}.{name}")


class ErrorPrefixTest(ScriptTestCase):

    def test_prefix_derived_from_artifact_id(self):
        errors = (self.full / SUPPORT / "HttpErrors.java").read_text(encoding="utf-8")
        self.assertIn('PREFIX = "DEMO"', errors)
        usage = (self.full / "docs.md").read_text(encoding="utf-8")
        self.assertIn("`DEMO_HTTP_ERROR`", usage)
        self.assertIn('"code": "DEMO_HTTP_ERROR"', usage)

    def test_prefix_override_and_stripping(self):
        cases = {
            "explicit": ("demo", ["--error-prefix", "DINGTALK"], "DINGTALK"),
            "bundle- stripped": ("bundle-ding-talk", [], "DING_TALK"),
        }
        for label, (artifact, extra, expected) in cases.items():
            with self.subTest(label):
                project = self.tmp / f"prefix-{expected}"
                args = list(BASE_ARGS)
                args[args.index("--artifact-id") + 1] = artifact
                result = run(SCAFFOLD, "--dir", str(project), *args, "--node", "MyNode", *extra)
                self.assertEqual(result.returncode, 0, result.stderr)
                errors = (project / SUPPORT / "HttpErrors.java").read_text(encoding="utf-8")
                self.assertIn(f'PREFIX = "{expected}"', errors)
                self.assertEqual(self.validate(project, "--strict").returncode, 0)

    def test_missing_directory(self):
        result = self.validate(self.tmp / "does-not-exist")
        self.assertEqual(result.returncode, 1)


SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def semver(text: str) -> tuple:
    match = SEMVER.match(text)
    assert match, f"不是 semver: {text!r}"
    return tuple(int(p) for p in match.groups())


class UpdateCheckTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="bundle-skill-update-"))
        cls.local = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def check(self, *args: str, env: dict = None) -> dict:
        result = subprocess.run([sys.executable, str(UPDATE_CHECK), *args],
                                capture_output=True, text=True, encoding="utf-8",
                                env={**os.environ, **(env or {})})
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, result.stdout)
        return json.loads(lines[0])

    def remote(self, name: str, **manifest) -> str:
        path = self.tmp / name
        path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        return path.as_uri()

    def bumped(self, index: int) -> str:
        parts = list(semver(self.local["version"]))
        parts[index] += 1
        parts[index + 1:] = [0] * (2 - index)
        return ".".join(map(str, parts))

    def test_local_version_json_is_valid(self):
        self.assertLessEqual(semver(self.local["minVersion"]), semver(self.local["version"]))
        self.assertRegex(self.local["date"], r"^\d{4}-\d{2}-\d{2}$")
        notes = self.local["notes"]
        self.assertTrue(isinstance(notes, list) and 1 <= len(notes) <= 3, notes)
        self.assertTrue(all(isinstance(n, str) and n.strip() for n in notes), notes)

    def test_newer_version_is_reported(self):
        latest = self.bumped(2)
        result = self.check("--url", self.remote("newer.json", version=latest,
                                                 minVersion=self.local["version"],
                                                 date="2099-01-01", notes=["改了 A", "改了 B"]))
        self.assertEqual(result["checked"], "url")
        self.assertEqual(result["current"], self.local["version"])
        self.assertEqual(result["latest"], latest)
        self.assertTrue(result["updateAvailable"])
        self.assertFalse(result["required"])
        self.assertEqual(result["notes"], ["改了 A", "改了 B"])
        self.assertEqual(Path(result["skillDir"]), ROOT)

    def test_below_min_version_is_required(self):
        latest = self.bumped(0)
        result = self.check("--url", self.remote("required.json", version=latest,
                                                 minVersion=latest, notes=["必须更新"]))
        self.assertTrue(result["updateAvailable"])
        self.assertTrue(result["required"])

    def test_same_version_is_quiet(self):
        result = self.check("--url", self.remote("same.json", version=self.local["version"],
                                                 minVersion=self.local["minVersion"],
                                                 notes=["不应展示"]))
        self.assertEqual(result["checked"], "url")
        self.assertFalse(result["updateAvailable"])
        self.assertFalse(result["required"])
        self.assertEqual(result["notes"], [])

    def test_unreachable_or_invalid_remote_does_not_fail(self):
        broken = self.tmp / "broken.json"
        broken.write_text("<html>not json</html>", encoding="utf-8")
        for label, url in {"missing": (self.tmp / "missing.json").as_uri(),
                           "not json": broken.as_uri(),
                           "no version": self.remote("noversion.json", notes=["x"])}.items():
            with self.subTest(label):
                result = self.check("--url", url)
                self.assertEqual(result["checked"], "failed")
                self.assertFalse(result["updateAvailable"])
                self.assertIsNone(result["latest"])

    def test_disabled_by_env_skips_network(self):
        result = self.check(env={"BUILDIFY_SKILL_NO_UPDATE_CHECK": "1"})
        self.assertEqual(result["checked"], "skipped")
        self.assertEqual(result["current"], self.local["version"])
        self.assertFalse(result["updateAvailable"])


@unittest.skipUnless(os.environ.get("RUN_MAVEN") == "1" and shutil.which("mvn"),
                     "设置 RUN_MAVEN=1 且安装 Maven 后执行")
class MavenBuildTest(ScriptTestCase):

    def test_full_scaffold_builds(self):
        project = self.copy_full()
        result = subprocess.run(["mvn", "-q", "-B", "clean", "package"], cwd=project,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        jars = [p for p in (project / "target").glob("demo-*.jar")
                if not p.name.startswith("original-")]
        self.assertTrue(jars, "未生成 fat JAR")


if __name__ == "__main__":
    unittest.main()
