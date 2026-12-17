import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { isAbsolute } from 'node:path';

export type Row = { path: string; branch: string; project: string; task?: string; primary?: string; created?: boolean };
export type Search = { checkouts: Row[]; warnings: string[] };
export type Work = { project: string; assignment: string; newTask: string };
export const taskPattern = '^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$';

type Tree = { path: string; branch: string; task: string; managed: boolean; missing?: boolean };
type Project = { name: string; root: string };
export type Plan = { project: Project; work: Work; trees: Tree[] };

async function command(pi: ExtensionAPI, cwd: string, exe: string, args: string[], signal?: AbortSignal) {
  const result = await pi.exec(exe, args, { cwd, signal, timeout: 30000, maxBuffer: 1024 * 1024 });
  if (result.code !== 0 || result.truncated) throw new Error(result.stderr || `${exe} did not complete; inspect the worktree list before retrying`);
  return result.stdout;
}

async function inventory(pi: ExtensionAPI, project: Project, signal?: AbortSignal): Promise<Tree[]> {
  const state = JSON.parse(await command(pi, project.root, 'wt', ['list', '--all', '--json'], signal));
  if (state.project.root !== project.root || state.project.name !== project.name || state.omitted !== 0) {
    throw new Error('Project changed or WT inventory incomplete. No work dispatched.');
  }
  return state.worktrees.filter((tree: Tree) => tree.managed);
}

export async function planWork(pi: ExtensionAPI, work: Work, search: Search, ctx: ExtensionContext, signal?: AbortSignal): Promise<Plan> {
  if (!new RegExp(taskPattern).test(work.newTask)) throw new Error('Choose a short descriptive WT task name');
  const roots = new Map(search.checkouts.map(row => [row.primary ?? row.path, row.project]));
  const warning = search.warnings.length ? `Search incomplete:\n${search.warnings.join('\n')}` : '';
  if (!roots.size) throw new Error(warning || `No matching Git project for ${work.project}`);
  const paths = [...roots.keys()];
  const root = paths.length === 1 && !warning ? paths[0] : await ctx.ui.select(
    [warning, 'Which repository should own this task?'].filter(Boolean).join('\n'), paths, { signal });
  if (!root || !roots.has(root) || signal?.aborted) throw new Error('No worktree selected or created');
  const project = { name: roots.get(root)!, root };
  if (project.name === 'Bernstein') throw new Error('Bernstein is reserved for the coordinator. Set wt.project to a different project name.');
  return { project, work, trees: await inventory(pi, project, signal) };
}

export async function chooseTask(pi: ExtensionAPI, plan: Plan, related: string[], ctx: ExtensionContext, signal?: AbortSignal): Promise<Row> {
  const { project, work, trees } = plan;
  const same = (a: Tree, b: Tree) => a.task === b.task && a.path === b.path && a.branch === b.branch && !!a.missing === !!b.missing;
  const names = new Set(related);
  if (trees.some(t => t.task === work.newTask)) names.add(work.newTask);
  if ([...names].some(name => !trees.some(t => t.task === name))) throw new Error('Unknown WT candidate; no work dispatched');
  const choices = trees.filter(t => names.has(t.task) && !t.missing);
  const labels = choices.map(t => `${t.task} — ${t.path}`);
  let chosen: Tree | undefined;
  if (choices.length) {
    const selection = await ctx.ui.select('Use a related worktree or start a new one?', [...labels, 'Create a new worktree'], { signal });
    if (!selection) throw new Error('Canceled; no worktree opened or created');
    chosen = choices[labels.indexOf(selection)];
  }
  const current = await inventory(pi, project, signal);
  if (trees.length !== current.length || !trees.every(t => current.some(c => same(t, c)))) throw new Error('Worktree choices changed. Search again.');
  signal?.throwIfAborted();
  const created = !chosen;
  if (!chosen) {
    // An exact-name collision still offers a genuinely new worktree, never implicit reuse.
    let task = work.newTask;
    for (let n = 2; current.some(t => t.task === task); n++) task = `${work.newTask.slice(0, 63 - String(n).length)}-${n}`;
    if ((await command(pi, project.root, 'git', ['status', '--porcelain', '--untracked-files=normal'], signal)).trim()) {
      throw new Error('Primary checkout has uncommitted changes. No worktree created; nothing moved or stashed.');
    }
    signal?.throwIfAborted();
    const made = JSON.parse(await command(pi, project.root, 'wt', ['new', task, '--json']));
    chosen = made.worktree;
    if (!chosen?.managed || chosen.task !== task || made.project.root !== project.root || made.project.name !== project.name ||
        made.transition.targetPath !== chosen.path || !isAbsolute(chosen.path) || chosen.path === project.root) {
      throw new Error('WT did not confirm the new worktree. Inspect the inventory; no assignment sent.');
    }
    if (signal?.aborted) throw new Error(`Created ${chosen.path}, but startup was canceled before binding its Pi`);
  }
  return { project: project.name, path: chosen.path, branch: chosen.branch, task: chosen.task, created };
}
