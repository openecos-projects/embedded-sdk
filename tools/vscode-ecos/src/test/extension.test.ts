import assert from "node:assert/strict";
import Module from "node:module";
import {test} from "node:test";
import * as path from "node:path";
import {CliClient} from "../client";

function event<T>() {
  let listener: (event: T) => unknown;
  return {
    subscribe(callback: typeof listener) { listener = callback; return {dispose() {}}; },
    async fire(value: T) { await listener(value); },
  };
}

test("extension enforces trust and binds tasks and Board changes to each project", async (t) => {
  const roots = [
    path.join(process.cwd(), "Workspace One", "工程"),
    path.join(process.cwd(), "Workspace Two"),
  ];
  const commands = new Map<string, () => Promise<void>>();
  const errors: string[] = [];
  const listErrors: {exitCode: number; code: string; message: string}[] = [];
  const published: string[] = [];
  let diagnostics: string[] = [];
  let choices: unknown[] = [];
  let confirmation: string | undefined = "Switch Board";
  const calls: {command: string; args: readonly string[]; cwd: string; trusted: boolean}[] = [];
  const metadataCreate = event<{fsPath: string}>();
  const metadataChange = event<{fsPath: string}>();
  const metadataDelete = event<{fsPath: string}>();
  const editorChange = event<void>();
  const taskEnd = event<{execution: {task: {definition: Record<string, string>}}}>();
  const projectInfo = new Map<string, Record<string, unknown>>();
  const warnings = new Map<string, string>();
  const launchers = new Map<string, string>();
  const debugPrograms: string[] = [];
  let diagnosticClears = 0;
  let acceptPick = true;
  const status = {text: "", visible: false, show() {this.visible = true;}, hide() {this.visible = false;}, dispose() {}};
  let held: {command: string; root: string; reached: () => void; wait: Promise<void>} | undefined;
  function pause(command: string, root: string) {
    let resume!: () => void;
    let reached!: () => void;
    const ready = new Promise<void>((resolve) => { reached = resolve; });
    const wait = new Promise<void>((resolve) => { resume = resolve; });
    held = {command, root, reached, wait};
    return {ready, resume};
  }
  let provider: {
    provideTasks(): Promise<unknown[]>;
    resolveTask(task: Task): Promise<Task | undefined>;
  } | undefined;

  class EventEmitter {
    event = () => ({dispose() {}});
    fire(): void {}
  }
  class TreeItem {
    id?: string;
    description?: string;
    tooltip?: string;
    iconPath?: unknown;
    constructor(public readonly label: string, public readonly collapsibleState?: number) {}
  }
  let tree: {getChildren(item?: TreeItem): TreeItem[]};
  const details = (root: string) => {
    const node = tree.getChildren().find((item) => item.id === root);
    assert.ok(node);
    return Object.fromEntries(tree.getChildren(node).map((child) => [child.label, child.description]));
  };
  class ProcessExecution {
    constructor(public readonly process: string, public readonly args: string[],
      public readonly options: {cwd: string}) {}
  }
  class Task {
    group?: unknown;
    constructor(public readonly definition: {project: string; operation: string},
      public readonly scope: unknown, public readonly name: string,
      public readonly source: string, public readonly execution: ProcessExecution) {}
  }
  const fake = {
    workspace: {
      isTrusted: false,
      findFiles: async () => roots.map((root) => ({fsPath: path.join(root, ".ecos", "project.yml")})),
      getConfiguration: (_name: string, uri: {fsPath: string}) => ({
        get: (_name: string, fallback: string) => launchers.get(uri.fsPath) || fallback,
      }),
      createFileSystemWatcher: (pattern: string) => {
        for (const file of ["project.yml", "project.config", "sdk.json"]) {
          assert.ok(pattern.includes(file));
        }
        return {
          onDidCreate: metadataCreate.subscribe,
          onDidChange: metadataChange.subscribe,
          onDidDelete: metadataDelete.subscribe,
          dispose() {},
        };
      },
      getWorkspaceFolder: (uri: {fsPath: string}) => ({uri, name: path.basename(uri.fsPath), index: 0}),
      onDidChangeWorkspaceFolders: () => ({dispose() {}}),
      onDidGrantWorkspaceTrust: () => ({dispose() {}}),
      onDidChangeConfiguration: () => ({dispose() {}}),
    },
    window: {
      activeTextEditor: undefined as {document: {uri: {fsPath: string}}} | undefined,
      registerTreeDataProvider: (_view: string, value: typeof tree) => {
        tree = value;
        return {dispose() {}};
      },
      onDidChangeActiveTextEditor: editorChange.subscribe,
      createStatusBarItem: () => status,
      createOutputChannel: () => ({append() {}, appendLine() {}, show() {}, dispose() {}}),
      showQuickPick: async (items: unknown[]) => { choices = items; return acceptPick ? items[0] : undefined; },
      showInformationMessage: async () => confirmation,
      showErrorMessage: (message: string) => { errors.push(message); },
      withProgress: async (_options: unknown, action: (progress: unknown, token: unknown) => Promise<unknown>) =>
        action({}, {onCancellationRequested: () => ({dispose() {}})}),
    },
    commands: {
      registerCommand: (name: string, command: () => Promise<void>) => {
        commands.set(name, command);
        return {dispose() {}};
      },
    },
    extensions: {getExtension: () => ({})},
    debug: {
      async startDebugging(_folder: unknown, config: {program: string}) {
        debugPrograms.push(config.program);
        return true;
      },
    },
    tasks: {
      onDidEndTask: taskEnd.subscribe,
      registerTaskProvider: (_type: string, value: typeof provider) => {
        provider = value;
        return {dispose() {}};
      },
      executeTask: async () => {},
    },
    languages: {
      createDiagnosticCollection: () => ({
        clear() { diagnosticClears++; diagnostics = []; },
        set(_uri: unknown, items: {code: string}[]) {
          const codes = items.map((item) => item.code);
          diagnostics.push(...codes);
          published.push(...codes);
        },
        dispose() {},
      }),
    },
    Uri: {
      file: (filename: string) => ({fsPath: filename, toString: () => `file://${filename}`}),
      parse: (value: string) => ({fsPath: value.slice(7), toString: () => value}),
    },
    EventEmitter,
    TreeItem,
    ThemeIcon: class { constructor(public readonly id: string) {} },
    ProcessExecution,
    Task,
    TaskScope: {Workspace: 1},
    TaskGroup: {Build: 1},
    TreeItemCollapsibleState: {Expanded: 2},
    StatusBarAlignment: {Left: 1},
    ProgressLocation: {Notification: 1},
    Diagnostic: class { code?: string; source?: string;
      constructor(public readonly range: unknown, public readonly message: string,
        public readonly severity: number) {} },
    DiagnosticSeverity: {Error: 0, Warning: 1, Information: 2},
    Range: class { constructor(..._args: number[]) {} },
  };

  const moduleWithLoad = Module as unknown as {
    _load(request: string, parent: unknown, isMain: boolean): unknown;
  };
  const originalLoad = moduleWithLoad._load;
  moduleWithLoad._load = function(request, parent, isMain) {
    return request === "vscode" ? fake : originalLoad.call(this, request, parent, isMain);
  };
  let activate: (context: any) => Promise<void>;
  try {
    ({activate} = require("../extension") as typeof import("../extension"));
  } finally {
    moduleWithLoad._load = originalLoad;
  }

  const originalRun = CliClient.prototype.run;
  CliClient.prototype.run = (async function(command, args, cwd, trusted) {
    calls.push({command, args, cwd, trusted});
    const failure = command === "project.list" && listErrors.shift();
    if (failure) {
      return {exitCode: failure.exitCode, envelope: {
        cli_version: "3.1.1", schema_version: "1.0", command, status: "error", data: null,
        diagnostics: [{severity: "error", code: failure.code, message: failure.message}],
      }};
    }
    const data: Record<string, unknown> = {
      "schema.list": {schemas: []},
      "project.info": {
        path: cwd, name: path.basename(cwd), example: "hello",
        sdk: {id: "ecos-embedded-sdk", version: "3.0.0", kind: "checkout"},
        board: "old", target: "soc", profile: "default", configured: true,
        built: false, outputs: {}, ...projectInfo.get(cwd),
      },
      "toolchain.status": {selection: {id: "xpack", release: "15.2.0-1"},
        installation: {state: "installed", debugger: "test-gdb"}},
      "project.list": {
        boards: [
          {id: "other", name: "Other Board", target: "other-soc"},
          {id: "new", name: "New Board", target: "soc"},
        ],
        examples: [
          ...args.includes("--example") ? [] : [{name: "blink", supported_boards: ["other"]}],
          {name: "hello", supported_boards: ["new"]},
        ],
      },
      "board.describe": {id: "new", target: "soc", profiles: [],
        default_profile: null, capabilities: [],
        debug: {adapter: "cppdbg", server_address: "localhost:3333", stop_at_entry: true}},
      "project.set-board": {board: "new", target: "soc", changed: true},
    };
    const warning = command === "project.info" && warnings.get(cwd);
    if (held?.command === command && held.root === cwd) {
      const current = held;
      held = undefined;
      current.reached();
      await current.wait;
    }
    return {exitCode: 0, envelope: {
      cli_version: "3.0.0.dev0", schema_version: "1.0", command,
      status: "ok", data: data[command] || {},
      diagnostics: warning ? [{severity: "warning", code: warning, message: warning}] : [],
    }};
  }) as typeof originalRun;
  try {
    await activate({subscriptions: []});
    assert.deepEqual(calls.map((call) => call.command), [
      "schema.list", "project.info", "project.info",
    ]);
    assert.equal((await provider?.provideTasks())?.length, 0);
    await commands.get("ecos.selectBoard")?.();
    assert.match(errors[0], /Trust this workspace/);
    assert.equal(calls.some((call) => call.command === "project.set-board"), false);

    fake.workspace.isTrusted = true;
    await commands.get("ecos.refresh")?.();
    const tasks = await provider?.provideTasks() as Task[];
    assert.equal(tasks.length, 10);
    for (const task of tasks) {
      assert.equal(task.execution.options.cwd, task.definition.project);
      assert.deepEqual(task.execution.args.slice(-2), ["--project", task.definition.project]);
    }

    fake.window.activeTextEditor = {document: {uri: {fsPath: path.join(roots[0], "main.c")}}};
    const selectBoard = commands.get("ecos.selectBoard")!;
    const filtered = ["project", "list", "--example", "hello", "--format", "json"];
    const unfiltered = ["project", "list", "--format", "json"];
    const supported = [{
      id: "new", label: "New Board", description: "new", detail: "Compatible with hello; Target soc",
    }];
    const unsupported = {
      exitCode: 2, code: "ECOS_USAGE_INVALID_ARGUMENTS", message: "unrecognized arguments: --example hello",
    };
    errors.length = 0;
    await t.test("one filtered catalog supplies the options, then preview precedes the change", async () => {
      calls.length = 0;
      await selectBoard();
      assert.deepEqual(calls.filter((c) => c.command.endsWith(".list") && c.command !== "schema.list")
        .map((c) => c.args), [filtered]);
      assert.equal(calls[0].cwd, roots[0]);
      assert.deepEqual(choices, supported);
      const selections = calls.filter((call) => call.command === "project.set-board");
      assert.equal(selections.length, 2);
      assert.equal(selections[0].cwd, roots[0]);
      assert.equal(selections[0].args.includes("--dry-run"), true);
      assert.equal(selections[1].args.includes("--dry-run"), false);
      assert.deepEqual(errors, []);
    });

    await t.test("legacy CLI falls back silently and cancellation stops after preview", async () => {
      calls.length = 0;
      listErrors.push(unsupported);
      confirmation = undefined;
      await selectBoard();
      assert.deepEqual(calls.map((c) => c.command), [
        "project.list", "project.list", "board.describe", "project.set-board",
      ]);
      assert.deepEqual(calls.slice(0, 2).map((c) => c.args), [filtered, unfiltered]);
      assert.deepEqual(choices, supported);
      assert.ok(calls[3].args.includes("--dry-run"));
      assert.deepEqual(published, []);
      assert.deepEqual(errors, []);
    });

    await t.test("catalog failures retain their diagnostics without masking or extra retries", async () => {
      const failed = {exitCode: 3, code: "ECOS_SDK_RESOLUTION_FAILED", message: "Missing SDK"};
      const usage = {...unsupported, message: "argument --example: expected one argument"};
      for (const failures of [[usage], [failed], [unsupported, failed]]) {
        calls.length = 0;
        listErrors.push(...failures);
        await selectBoard();
        const last = failures[failures.length - 1];
        assert.deepEqual(calls.map((c) => c.args), [filtered, unfiltered].slice(0, failures.length));
        assert.equal(errors.pop(), `Error: ${last.message}`);
        assert.deepEqual(diagnostics, [last.code]);
      }
      await selectBoard();
      assert.deepEqual(diagnostics, []);
    });

    const refresh = commands.get("ecos.refresh")!;
    const [a, b] = roots;
    const focus = (root: string) => {
      fake.window.activeTextEditor = {document: {uri: {fsPath: path.join(root, "main.c")}}};
    };
    const pin = {fsPath: path.join(b, ".ecos", "sdk.json")};

    await t.test("a pending refresh never redirects a clean or flash from B to A", async () => {
      focus(b);
      calls.length = 0;
      const hold = pause("toolchain.status", a);
      const pending = refresh();
      await hold.ready;
      assert.deepEqual(tree.getChildren().map((node) => node.id), roots);
      assert.deepEqual(await provider?.provideTasks(), []);
      assert.equal(await provider?.resolveTask(tasks[0]), undefined);
      for (const operation of ["clean", "flash"]) {
        await commands.get("ecos." + operation)!();
        assert.match(errors.pop()!, /refresh/);
      }
      assert.equal(calls.some((c) => c.command === "clean" || c.command === "flash"), false);
      hold.resume();
      await pending;
      await commands.get("ecos.clean")!();
      const clean = calls.find((c) => c.command === "clean")!;
      assert.equal(clean.cwd, b);
      assert.deepEqual(clean.args, ["clean", "--project", b, "--format", "json"]);
    });

    await t.test("the latest refresh wins for roots, diagnostics, and board status", async () => {
      focus(a);
      warnings.set(a, "OBSOLETE");
      projectInfo.set(a, {board: "obsolete"});
      const hold = pause("toolchain.status", a);
      const first = refresh();
      await hold.ready;
      assert.deepEqual(diagnostics, []);
      warnings.set(a, "CURRENT");
      projectInfo.set(a, {board: "current"});
      roots.pop();
      await metadataDelete.fire({fsPath: path.join(b, ".ecos", "project.yml")});
      hold.resume();
      await first;
      assert.deepEqual(tree.getChildren().map((node) => node.id), [a]);
      assert.equal(details(a).Board, "current");
      assert.deepEqual(diagnostics, ["CURRENT"]);
      assert.equal(published.includes("OBSOLETE"), false);
      assert.ok(status.text.endsWith("current"));

      focus(b);
      acceptPick = false;
      calls.length = 0;
      await commands.get("ecos.clean")!();
      assert.equal(calls.length, 0, "an unmatched editor requires explicit selection");
      acceptPick = true;
      warnings.clear();
      roots.push(b);
      await metadataCreate.fire({fsPath: path.join(b, ".ecos", "project.yml")});
      assert.deepEqual(tree.getChildren().map((node) => node.id), roots);
      assert.deepEqual(diagnostics, []);
    });

    await t.test("metadata and completed tasks refresh only the affected project", async () => {
      focus(b);
      calls.length = 0;
      projectInfo.set(b, {board: "migrated", sdk: {version: "3.2.0-rc.1", kind: "release"}, configured: false});
      await metadataChange.fire(pin);
      assert.equal(details(b).SDK, "3.2.0-rc.1 (release)");
      assert.equal(details(b).Build, "Needs configure");
      projectInfo.set(b, {board: "migrated", built: true, outputs: {elf: "old.elf"}});
      await taskEnd.fire({execution: {task: {definition: {type: "ecos", operation: "build", project: b}}}});
      assert.equal(details(b).Build, "Current");
      assert.equal(calls.filter((c) => c.command === "project.info").length, 2);
      assert.ok(calls.every((c) => c.cwd === b));

      calls.length = 0;
      focus(a);
      await editorChange.fire();
      assert.ok(status.text.endsWith("current"));
      focus(b);
      await editorChange.fire();
      assert.ok(status.text.endsWith("migrated"));
      await taskEnd.fire({execution: {task: {definition: {type: "other", operation: "build", project: b}}}});
      assert.equal(calls.length, 0);
    });

    await t.test("debug rechecks project.info before using any ELF", async () => {
      calls.length = 0;
      const debug = commands.get("ecos.debug")!;
      projectInfo.set(b, {configured: false});
      await debug();
      assert.match(errors.pop()!, /Build the ECOS project/);
      assert.deepEqual(calls.map((c) => c.command), ["schema.list", "project.info"]);
      assert.deepEqual(debugPrograms, []);
      assert.equal(details(b).Build, "Needs configure");
      projectInfo.set(b, {built: true, outputs: {elf: "verified.elf"}});
      await debug();
      assert.deepEqual(debugPrograms, ["verified.elf"]);

      const hold = pause("toolchain.status", b);
      const pending = debug();
      await hold.ready;
      projectInfo.set(b, {configured: false});
      await metadataChange.fire(pin);
      hold.resume();
      await pending;
      assert.match(errors.pop()!, /refresh/);
      assert.deepEqual(debugPrograms, ["verified.elf"]);
    });

    await t.test("out-of-order per-project refreshes preserve the latest data", async () => {
      const hold = pause("toolchain.status", b);
      const first = metadataChange.fire(pin);
      await hold.ready;
      projectInfo.set(b, {board: "latest"});
      await metadataChange.fire({fsPath: path.join(b, ".ecos", "project.config")});
      hold.resume();
      await first;
      assert.equal(details(b).Board, "latest");
    });

    await t.test("a late task completion during discovery is replayed for the affected root", async () => {
      projectInfo.set(b, {configured: false});
      const hold = pause("toolchain.status", b);
      const pending = refresh();
      await hold.ready;
      calls.length = 0;
      projectInfo.set(b, {built: true, outputs: {elf: "new.elf"}});
      await taskEnd.fire({execution: {task: {definition: {type: "ecos", operation: "build", project: b}}}});
      hold.resume();
      await pending;
      assert.equal(details(b).Build, "Current");
      assert.deepEqual(calls.map((c) => c.command), ["schema.list", "project.info", "toolchain.status"]);
      assert.ok(calls.every((c) => c.cwd === b));
    });

    await t.test("an inherited pin refreshes nested projects and the deepest root receives the command", async () => {
      const nested = path.join(b, "embedded");
      roots.push(nested);
      await refresh();
      projectInfo.set(nested, {board: "from-parent-pin"});
      calls.length = 0;
      await metadataChange.fire(pin);
      assert.deepEqual(calls.filter((c) => c.command === "project.info").map((c) => c.cwd), [b, nested]);
      assert.equal(calls.filter((c) => c.command === "schema.list").length, 1);
      assert.equal(details(nested).Board, "from-parent-pin");
      focus(nested);
      calls.length = 0;
      await commands.get("ecos.build")!();
      assert.equal(calls.find((c) => c.command === "build")?.cwd, nested);
      assert.ok(calls.every((c) => c.cwd === nested));
      roots.pop();
      focus(b);
    });

    await t.test("launcher checks are scoped to one pass and per-project CLI paths", async () => {
      launchers.set(a, "./ecos");
      launchers.set(b, "./ecos");
      calls.length = 0;
      await refresh();
      assert.equal(calls.filter((c) => c.command === "schema.list").length, 2);
      launchers.clear();
    });

    await t.test("a 10-project workspace needs one contract check per pass and a local build refresh", async () => {
      for (let i = 0; i < 8; i++) { roots.push(path.join(process.cwd(), "Extra " + i)); }
      diagnosticClears = 0;
      calls.length = 0;
      await refresh();
      assert.equal(calls.length, 21);
      assert.equal(calls.filter((c) => c.command === "schema.list").length, 1);
      assert.equal(calls.filter((c) => c.command === "project.info").length, 10);
      assert.equal(calls.filter((c) => c.command === "toolchain.status").length, 10);

      calls.length = 0;
      assert.equal((await provider?.provideTasks())?.length, 50);
      assert.deepEqual(calls.map((c) => c.command), ["schema.list"]);
      calls.length = 0;
      await commands.get("ecos.build")!();
      assert.deepEqual(calls.map((c) => c.command), ["schema.list", "build", "project.info", "toolchain.status"]);
      assert.ok(calls.every((c) => c.cwd === b));
      assert.equal(diagnosticClears, 0);
      warnings.set(a, "WARNING_A");
      warnings.set(b, "WARNING_B");
      await refresh();
      assert.equal(diagnosticClears, 1);
      assert.deepEqual(diagnostics.sort(), ["WARNING_A", "WARNING_B"]);
    });
  } finally {
    CliClient.prototype.run = originalRun;
  }
});
