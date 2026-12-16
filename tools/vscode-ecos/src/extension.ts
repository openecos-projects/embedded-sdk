import * as path from "node:path";
import * as vscode from "vscode";
import {CliClient, CliRun} from "./client";
import {cliArguments, CliDiagnostic, CliEnvelope} from "./contract";
import {resolveLauncher} from "./launcher";

interface ProjectInfo {
  path: string;
  name: string;
  example: string;
  sdk: {id: string; version: string; kind: string};
  board: string | null;
  target: string;
  profile: string | null;
  configured: boolean;
  built: boolean;
  outputs: {elf?: string};
}

interface ExampleCatalog {
  boards: {id: string; name: string; target: string}[];
  examples: {name: string; supported_boards: string[]}[];
}

// Older CLI versions report unknown options as generic argparse usage errors.
function unsupportedExampleFilter(result: CliRun, extras: readonly string[]): boolean {
  const {command, status, diagnostics} = result.envelope;
  return command === "project.list" && extras.length === 2 && extras[0] === "--example" &&
    result.exitCode === 2 && status === "error" && diagnostics.length === 1 &&
    diagnostics[0].severity === "error" && diagnostics[0].code === "ECOS_USAGE_INVALID_ARGUMENTS" &&
    diagnostics[0].message === `unrecognized arguments: --example ${extras[1]}`;
}

interface BoardDescription {
  id: string;
  target: string;
  profiles: string[];
  default_profile: string | null;
  capabilities: string[];
  debug?: {adapter: "cppdbg"; server_address: string; stop_at_entry: boolean} | null;
}

interface ToolchainStatus {
  installation: {state: string; debugger?: string};
  selection: {release: string; id: string};
}

interface ProjectState {
  root: string;
  info?: ProjectInfo;
  toolchain?: ToolchainStatus;
  error?: string;
}

type Issues = Map<string, readonly CliDiagnostic[]>;

interface Inspection {
  state: ProjectState;
  issues: Issues;
}

interface InvokeOptions {
  signal?: AbortSignal;
  showOutput?: boolean;
  issues?: Issues;
}

type Operation = "configure" | "build" | "clean" | "flash" | "monitor";
const OPERATIONS: readonly Operation[] = ["configure", "build", "clean", "flash", "monitor"];

function contains(root: string, file: string): boolean {
  const relative = path.relative(root, file);
  return relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative);
}

class ProjectTree implements vscode.TreeDataProvider<vscode.TreeItem> {
  private readonly change = new vscode.EventEmitter<vscode.TreeItem | undefined>();
  readonly onDidChangeTreeData = this.change.event;

  constructor(private readonly states: Map<string, ProjectState>) {}

  refresh(): void { this.change.fire(undefined); }
  getTreeItem(item: vscode.TreeItem): vscode.TreeItem { return item; }

  getChildren(item?: vscode.TreeItem): vscode.TreeItem[] {
    if (!item) {
      return [...this.states.values()].map((state) => {
        const node = new vscode.TreeItem(
          state.info?.name || path.basename(state.root),
          vscode.TreeItemCollapsibleState.Expanded
        );
        node.id = state.root;
        node.description = state.info?.board || (state.error ? "Unavailable" : "No Board");
        node.tooltip = state.root;
        node.iconPath = new vscode.ThemeIcon("circuit-board");
        return node;
      });
    }
    const state = this.states.get(item.id || "");
    if (!state) { return []; }
    if (!state.info) { return [this.detail("Status", state.error || "Unknown")]; }
    const info = state.info;
    return [
      this.detail("SDK", `${info.sdk.version} (${info.sdk.kind})`),
      this.detail("Board", info.board || "None"),
      this.detail("Target", info.target),
      this.detail("Profile", info.profile || "Default"),
      this.detail("Toolchain", state.toolchain?.installation.state || "Not checked"),
      this.detail("Build", info.built ? "Current" : info.configured ? "Needs build" : "Needs configure"),
    ];
  }

  private detail(label: string, value: string): vscode.TreeItem {
    const item = new vscode.TreeItem(label);
    item.description = value;
    return item;
  }
}

class EcosWorkspace implements vscode.TaskProvider {
  private readonly states = new Map<string, ProjectState>();
  private readonly tree = new ProjectTree(this.states);
  private readonly diagnostics = vscode.languages.createDiagnosticCollection("ecos");
  private readonly issues = new Map<string, Issues>();
  private discovery?: symbol;
  private readonly updating = new Map<string, symbol>();
  private readonly pending = new Set<string>();
  private readonly channels = new Map<string, vscode.OutputChannel>();
  private readonly status = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 90);

  constructor(private readonly context: vscode.ExtensionContext) {
    context.subscriptions.push(this.diagnostics, this.status);
    context.subscriptions.push(vscode.window.registerTreeDataProvider("ecos.projects", this.tree));
    context.subscriptions.push(vscode.tasks.registerTaskProvider("ecos", this));
    context.subscriptions.push(vscode.workspace.onDidChangeWorkspaceFolders(() => void this.refresh()));
    context.subscriptions.push(vscode.workspace.onDidGrantWorkspaceTrust(() => void this.refresh()));
    context.subscriptions.push(vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("ecos.cliPath")) { void this.refresh(); }
    }));
    const metadata = vscode.workspace.createFileSystemWatcher("**/.ecos/{project.yml,sdk.json,project.config}");
    context.subscriptions.push(
      metadata,
      metadata.onDidCreate((uri) => this.metadataChanged(uri)),
      metadata.onDidChange((uri) => this.metadataChanged(uri)),
      metadata.onDidDelete((uri) => this.metadataChanged(uri, true)),
      vscode.window.onDidChangeActiveTextEditor(() => this.updateStatus()),
      vscode.tasks.onDidEndTask(({execution}) => {
        const {type, project, operation} = execution.task.definition;
        if (type === "ecos" && typeof project === "string" && OPERATIONS.includes(operation)) {
          return this.refreshProjects([project]);
        }
      }),
    );
    this.status.command = "ecos.refresh";
    this.status.tooltip = "Refresh ECOS projects";
  }

  private channel(root: string): vscode.OutputChannel {
    let channel = this.channels.get(root);
    if (!channel) {
      channel = vscode.window.createOutputChannel(`ECOS: ${path.basename(root)}`);
      this.channels.set(root, channel);
      this.context.subscriptions.push(channel);
    }
    return channel;
  }

  private configuredCli(root: string): string {
    return vscode.workspace.getConfiguration("ecos", vscode.Uri.file(root)).get<string>("cliPath", "ecos");
  }

  private updateIssues(root: string, updates: Issues): boolean {
    const commands = this.issues.get(root) || new Map<string, readonly CliDiagnostic[]>();
    let changed = false;
    for (const [command, items] of updates) {
      if (items.length) {
        commands.set(command, items);
        changed = true;
      } else if (commands.delete(command)) {
        changed = true;
      }
    }
    if (commands.size) { this.issues.set(root, commands); }
    else { this.issues.delete(root); }
    return changed;
  }

  private renderDiagnostics(): void {
    const byUri = new Map<string, vscode.Diagnostic[]>();
    for (const [root, commands] of this.issues) {
      for (const items of commands.values()) {
        for (const item of items) {
          const filename = item.resource && path.isAbsolute(item.resource)
            ? item.resource : path.join(root, ".ecos", "project.yml");
          const uri = vscode.Uri.file(filename);
          const detail = [item.field, item.message, item.suggestion].filter(Boolean).join("\n");
          const diagnostic = new vscode.Diagnostic(
            new vscode.Range(0, 0, 0, 1), detail,
            item.severity === "error" ? vscode.DiagnosticSeverity.Error :
              item.severity === "warning" ? vscode.DiagnosticSeverity.Warning :
                vscode.DiagnosticSeverity.Information
          );
          diagnostic.code = item.code;
          diagnostic.source = "ECOS";
          const key = uri.toString();
          byUri.set(key, [...(byUri.get(key) || []), diagnostic]);
        }
      }
    }
    this.diagnostics.clear();
    for (const [key, values] of byUri) {
      this.diagnostics.set(vscode.Uri.parse(key), values);
    }
  }

  private async invoke<T>(
    root: string, command: string, extras: readonly string[] = [],
    options: InvokeOptions = {}
  ): Promise<CliEnvelope<T>> {
    const args = cliArguments(command, root, extras);
    const channel = this.channel(root);
    if (options.showOutput) { channel.show(true); }
    const result = await new CliClient(this.configuredCli(root)).run<T>(
      command, args, root, vscode.workspace.isTrusted, options.signal,
      (message) => channel.append(message)
    );
    if (unsupportedExampleFilter(result, extras)) {
      return this.invoke<T>(root, command, [], options);
    }
    if (options.issues) {
      options.issues.set(command, result.envelope.diagnostics);
    } else if (this.updateIssues(root, new Map([[command, result.envelope.diagnostics]]))) {
      this.renderDiagnostics();
    }
    if (result.exitCode !== 0 || result.envelope.status !== "ok") {
      const message = result.envelope.diagnostics.map((item) => item.message).join("\n") ||
        `ECOS ${command} failed with exit code ${result.exitCode}.`;
      throw new Error(message);
    }
    return result.envelope;
  }

  // schema.list checks the launcher contract, independent of the project's SDK pin.
  // Never reuse a successful check across refreshes or across relative launchers.
  private async compatible(root: string, checked?: Set<string>, issues?: Issues): Promise<void> {
    const cli = this.configuredCli(root);
    const key = !path.isAbsolute(cli) && /[\\/]/.test(cli) ? path.resolve(root, cli) : cli;
    if (checked?.has(key)) { return; }
    await this.invoke(root, "schema.list", [], {issues});
    checked?.add(key);
  }

  private async inspect(root: string, checked: Set<string>): Promise<Inspection> {
    const state: ProjectState = {root};
    const issues: Issues = new Map([["schema.list", []], ["project.info", []], ["toolchain.status", []]]);
    try {
      await this.compatible(root, checked, issues);
      const project = await this.invoke<ProjectInfo>(root, "project.info", [], {issues});
      state.info = project.data || undefined;
      if (vscode.workspace.isTrusted) {
        const toolchain = await this.invoke<ToolchainStatus>(root, "toolchain.status", [], {issues});
        state.toolchain = toolchain.data || undefined;
      }
    } catch (error) {
      state.error = String(error);
    }
    return {state, issues};
  }

  // Commit a complete snapshot synchronously. An older response cannot publish
  // a partial root list or clear diagnostics from a more recent inspection.
  private commit(inspections: Inspection[], full: boolean): void {
    if (full) { this.states.clear(); }
    let changed = false;
    for (const {state, issues} of inspections) {
      this.states.set(state.root, state);
      if (this.updateIssues(state.root, issues)) { changed = true; }
    }
    for (const root of this.issues.keys()) {
      if (!this.states.has(root)) {
        this.issues.delete(root);
        changed = true;
      }
    }
    if (changed) { this.renderDiagnostics(); }
    this.tree.refresh();
    this.updateStatus();
  }

  async refresh(): Promise<void> {
    const token = Symbol();
    this.discovery = token;
    this.updating.clear();
    try {
      const manifests = await vscode.workspace.findFiles("**/.ecos/project.yml", "**/{build,node_modules}/**");
      const roots = [...new Set(manifests.map((uri) => path.dirname(path.dirname(uri.fsPath))))].sort();
      const checked = new Set<string>();
      const next: Inspection[] = [];
      for (const root of roots) {
        if (token !== this.discovery) { return; }
        this.pending.delete(root);
        next.push(await this.inspect(root, checked));
      }
      if (token === this.discovery) { this.commit(next, true); }
    } finally {
      if (token === this.discovery) {
        this.discovery = undefined;
        const pending = [...this.pending];
        this.pending.clear();
        if (pending.length) { await this.refreshProjects(pending); }
      }
    }
  }

  private async refreshProjects(roots: string[], checked = new Set<string>()): Promise<void> {
    if (this.discovery) {
      for (const root of roots) { this.pending.add(root); }
      return;
    }
    const token = Symbol();
    const next: Inspection[] = [];
    for (const root of roots) {
      if (this.states.has(root)) { this.updating.set(root, token); }
    }
    for (const root of roots) {
      if (this.updating.get(root) === token) { next.push(await this.inspect(root, checked)); }
    }
    const current = next.filter(({state}) => this.updating.get(state.root) === token);
    for (const {state} of current) { this.updating.delete(state.root); }
    if (current.length) { this.commit(current, false); }
  }

  private metadataChanged(uri: vscode.Uri, removed = false): Promise<void> {
    const root = path.dirname(path.dirname(uri.fsPath));
    const file = path.basename(uri.fsPath);
    if (file === "project.yml" && (removed || !this.states.has(root))) {
      return this.refresh();
    }
    if (file === "sdk.json") {
      // The SDK resolver searches ancestors for an inherited pin.
      if (this.discovery) { return this.refresh(); }
      return this.refreshProjects([...this.states.keys()].filter((project) => contains(root, project)));
    }
    return this.refreshProjects([root]);
  }

  private updateStatus(): void {
    const active = this.activeProject();
    if (active?.info) {
      this.status.text = `$(circuit-board) ECOS ${active.info.board || active.info.target}`;
      this.status.show();
    } else {
      this.status.hide();
    }
  }

  private activeProject(): ProjectState | undefined {
    const activePath = vscode.window.activeTextEditor?.document.uri.fsPath;
    if (activePath) {
      return [...this.states.values()].sort((a, b) => b.root.length - a.root.length)
        .find((state) => contains(state.root, activePath));
    }
    return this.states.size === 1 ? [...this.states.values()][0] : undefined;
  }

  private isCurrent(state: ProjectState): boolean {
    return !this.discovery && !this.updating.has(state.root) && this.states.get(state.root) === state;
  }

  private requireCurrent(state?: ProjectState): void {
    if (this.discovery || (state && !this.isCurrent(state))) {
      throw new Error("ECOS projects are changing. Retry after the refresh completes.");
    }
  }

  private async chooseProject(): Promise<ProjectState | undefined> {
    const active = this.activeProject();
    this.requireCurrent(active);
    if (active) { return active; }
    const choices = [...this.states.values()].map((state) => ({
      label: state.info?.name || path.basename(state.root),
      description: state.root,
      state,
    }));
    const selected = await vscode.window.showQuickPick(choices, {placeHolder: "ECOS project"});
    this.requireCurrent(selected?.state);
    return selected?.state;
  }

  private requireTrusted(): void {
    if (!vscode.workspace.isTrusted) {
      throw new Error("Trust this workspace to change an ECOS project or run tools.");
    }
  }

  private async withProgress<T>(
    state: ProjectState, command: string, extras: readonly string[] = []
  ): Promise<CliEnvelope<T>> {
    this.requireTrusted();
    this.requireCurrent(state);
    const {root} = state;
    const checked = new Set<string>();
    await this.compatible(root, checked);
    const controller = new AbortController();
    return vscode.window.withProgress(
      {location: vscode.ProgressLocation.Notification, title: `ECOS ${command}`, cancellable: true},
      async (_progress, token) => {
        const subscription = token.onCancellationRequested(() => controller.abort());
        try {
          this.requireCurrent(state);
          const result = await this.invoke<T>(root, command, extras, {signal: controller.signal, showOutput: true});
          if (command === "project.set-board" || command === "project.set-profile") {
            if (this.issues.delete(root)) { this.renderDiagnostics(); }
          }
          return result;
        } finally {
          subscription.dispose();
          if (command === "toolchain.install") { await this.refresh(); }
          else { await this.refreshProjects([root], checked); }
        }
      }
    );
  }

  async selectBoard(): Promise<void> {
    this.requireTrusted();
    const state = await this.chooseProject();
    if (!state?.info) { return; }
    const name = state.info.example;
    const catalog = await this.invoke<ExampleCatalog>(state.root, "project.list", ["--example", name]);
    const example = catalog.data?.examples.find((item) => item.name === name);
    const supported = new Set(example?.supported_boards || []);
    const choices = (catalog.data?.boards || []).filter((board) => supported.has(board.id)).map((board) => ({
      label: board.name,
      description: board.id,
      detail: `Compatible with ${name}; Target ${board.target}`,
      id: board.id,
    }));
    const selected = await vscode.window.showQuickPick(choices, {placeHolder: "Compatible Boards"});
    if (!selected || selected.id === state.info.board) { return; }
    const board = await this.invoke<BoardDescription>(state.root, "board.describe", [selected.id]);
    await this.invoke(state.root, "project.set-board", [selected.id, "--dry-run"]);
    const confirmed = await vscode.window.showInformationMessage(
      `${selected.id} is compatible with ${name}. Target: ${board.data?.target}. Switch Board?`,
      {modal: true}, "Switch Board"
    );
    if (confirmed === "Switch Board") {
      await this.withProgress(state, "project.set-board", [selected.id]);
    }
  }

  async selectProfile(): Promise<void> {
    this.requireTrusted();
    const state = await this.chooseProject();
    if (!state?.info?.board) { return; }
    const board = await this.invoke<BoardDescription>(state.root, "board.describe", [state.info.board]);
    const selected = await vscode.window.showQuickPick(board.data?.profiles || [], {
      placeHolder: "Board profile",
    });
    if (selected && selected !== state.info.profile) {
      await this.invoke(state.root, "project.set-profile", [selected, "--dry-run"]);
      await this.withProgress(state, "project.set-profile", [selected]);
    }
  }

  async runOperation(operation: Exclude<Operation, "monitor">): Promise<void> {
    const state = await this.chooseProject();
    if (state?.info) { await this.withProgress(state, operation); }
  }

  async monitor(): Promise<void> {
    this.requireTrusted();
    const state = await this.chooseProject();
    if (!state?.info) { return; }
    await this.compatible(state.root);
    this.requireCurrent(state);
    await vscode.tasks.executeTask(this.makeTask("monitor", state.root));
  }

  async toolchainStatus(): Promise<void> {
    this.requireTrusted();
    const state = await this.chooseProject();
    if (!state) { return; }
    const response = await this.invoke<ToolchainStatus>(state.root, "toolchain.status");
    const data = response.data;
    if (data) {
      vscode.window.showInformationMessage(
        `${data.selection.id} ${data.selection.release}: ${data.installation.state}`
      );
    }
  }

  async toolchainInstall(): Promise<void> {
    this.requireTrusted();
    const state = await this.chooseProject();
    if (!state) { return; }
    const response = await this.invoke<ToolchainStatus>(state.root, "toolchain.status");
    const data = response.data;
    if (!data || data.installation.state === "installed") { return; }
    const choice = await vscode.window.showInformationMessage(
      `Install ${data.selection.id} ${data.selection.release}?`,
      {modal: true}, "Install Toolchain"
    );
    if (choice === "Install Toolchain") {
      await this.withProgress(state, "toolchain.install");
    }
  }

  async showSchema(): Promise<void> {
    const selected = await vscode.window.showQuickPick(
      ["board", "target", "component", "example"], {placeHolder: "Manifest schema"}
    );
    if (!selected) { return; }
    const root = (await this.chooseProject())?.root || vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    if (!root) { return; }
    const response = await this.invoke(root, "schema.describe", [selected]);
    const channel = this.channel(root);
    channel.appendLine(JSON.stringify(response.data, null, 2));
    channel.show(true);
  }

  async debug(): Promise<void> {
    this.requireTrusted();
    const state = await this.chooseProject();
    if (!state?.info) { return; }
    await this.compatible(state.root);
    const {data: info} = await this.invoke<ProjectInfo>(state.root, "project.info");
    this.requireCurrent(state);
    const verified = {...state, info: info || undefined};
    this.states.set(state.root, verified);
    this.tree.refresh();
    this.updateStatus();
    if (!info?.built || !info.outputs.elf) {
      throw new Error("Build the ECOS project before starting a debug session.");
    }
    const resource = info.board ? "board.describe" : "target.describe";
    const selected = info.board || info.target;
    const described = await this.invoke<BoardDescription>(state.root, resource, [selected]);
    const configuration = described.data?.debug;
    if (!configuration) {
      throw new Error(`${selected} does not declare a debug server configuration.`);
    }
    const toolchain = await this.invoke<ToolchainStatus>(state.root, "toolchain.status");
    const debuggerPath = toolchain.data?.installation.debugger;
    if (!debuggerPath) {
      throw new Error("The selected toolchain has no verified GDB executable.");
    }
    if (!vscode.extensions.getExtension("ms-vscode.cpptools")) {
      throw new Error("The C/C++ debug adapter is unavailable; install the Microsoft C/C++ extension.");
    }
    this.requireCurrent(verified);
    const folder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(state.root));
    const started = await vscode.debug.startDebugging(folder, {
      name: `ECOS ${selected}`,
      type: configuration.adapter,
      request: "launch",
      program: info.outputs.elf,
      cwd: state.root,
      MIMode: "gdb",
      miDebuggerPath: debuggerPath,
      miDebuggerServerAddress: configuration.server_address,
      stopAtEntry: configuration.stop_at_entry,
      launchCompleteCommand: "None",
    });
    if (!started) { throw new Error("VS Code could not start the ECOS debug session."); }
  }

  private makeTask(operation: Operation, root: string): vscode.Task {
    const launcher = resolveLauncher(this.configuredCli(root));
    const args = operation === "monitor"
      ? ["monitor", "--project", root]
      : [operation, "--project", root];
    const folder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(root));
    const task = new vscode.Task(
      {type: "ecos", operation, project: root}, folder || vscode.TaskScope.Workspace,
      `ECOS ${operation}: ${path.basename(root)}`, "ecos",
      new vscode.ProcessExecution(launcher.executable, [...launcher.prefixArgs, ...args], {cwd: root})
    );
    if (operation === "build") { task.group = vscode.TaskGroup.Build; }
    return task;
  }

  async provideTasks(): Promise<vscode.Task[]> {
    if (!vscode.workspace.isTrusted) { return []; }
    const tasks: vscode.Task[] = [];
    const checked = new Set<string>();
    const projects = new Map(this.states);
    for (const state of projects.values()) {
      if (!state.info || !this.isCurrent(state)) { continue; }
      try {
        await this.compatible(state.root, checked);
        for (const operation of OPERATIONS) {
          tasks.push(this.makeTask(operation, state.root));
        }
      } catch (error) {
        this.channel(state.root).appendLine(String(error));
      }
    }
    return tasks.filter((task) => this.isCurrent(projects.get(task.definition.project)!));
  }

  async resolveTask(task: vscode.Task): Promise<vscode.Task | undefined> {
    if (!vscode.workspace.isTrusted) { return undefined; }
    const {operation, project} = task.definition;
    const state = this.states.get(project);
    if (!state?.info || !this.isCurrent(state) || !OPERATIONS.includes(operation)) {
      return undefined;
    }
    await this.compatible(project);
    return this.isCurrent(state) ? this.makeTask(operation, project) : undefined;
  }
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const workspace = new EcosWorkspace(context);
  const commands: Record<string, () => Promise<void>> = {
    "ecos.refresh": () => workspace.refresh(),
    "ecos.selectBoard": () => workspace.selectBoard(),
    "ecos.selectProfile": () => workspace.selectProfile(),
    "ecos.configure": () => workspace.runOperation("configure"),
    "ecos.build": () => workspace.runOperation("build"),
    "ecos.clean": () => workspace.runOperation("clean"),
    "ecos.flash": () => workspace.runOperation("flash"),
    "ecos.monitor": () => workspace.monitor(),
    "ecos.toolchainStatus": () => workspace.toolchainStatus(),
    "ecos.toolchainInstall": () => workspace.toolchainInstall(),
    "ecos.showSchema": () => workspace.showSchema(),
    "ecos.debug": () => workspace.debug(),
  };
  for (const [name, command] of Object.entries(commands)) {
    context.subscriptions.push(vscode.commands.registerCommand(name, async () => {
      try { await command(); }
      catch (error) { vscode.window.showErrorMessage(String(error)); }
    }));
  }
  await workspace.refresh();
}

export function deactivate(): void {}
