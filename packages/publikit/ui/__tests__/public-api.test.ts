import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import ts from 'typescript';
import { expect, it } from 'vitest';

/**
 * Locks the names every entry point in `package.json` `exports` gives out,
 * types included. Moving files inside `src/` must leave this list unchanged;
 * a deliberate API change updates the snapshot file in the same commit.
 */

const packageRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');

type ExportTarget = string | { types?: string };

function readEntryPoints(): Array<{ specifier: string; file: string }> {
  const manifest = JSON.parse(readFileSync(resolve(packageRoot, 'package.json'), 'utf8')) as {
    name: string;
    exports: Record<string, ExportTarget>;
  };
  return Object.entries(manifest.exports).flatMap(([subpath, target]) =>
    typeof target === 'object' && target.types
      ? [{ specifier: manifest.name + subpath.slice(1), file: resolve(packageRoot, target.types) }]
      : [],
  );
}

function readCompilerOptions(): ts.CompilerOptions {
  const configPath = resolve(packageRoot, 'tsconfig.json');
  const config = ts.readConfigFile(configPath, ts.sys.readFile);
  return ts.parseJsonConfigFileContent(config.config, ts.sys, packageRoot).options;
}

function describeExport(checker: ts.TypeChecker, symbol: ts.Symbol): string {
  const typeOnly = symbol.declarations?.some(ts.isTypeOnlyImportOrExportDeclaration) ?? false;
  const target = symbol.flags & ts.SymbolFlags.Alias ? checker.getAliasedSymbol(symbol) : symbol;
  if (target.flags === ts.SymbolFlags.None || target.escapedName === 'unknown') {
    return `unresolved ${symbol.name}`;
  }
  const kind = !typeOnly && target.flags & ts.SymbolFlags.Value ? 'value' : 'type ';
  return `${kind} ${symbol.name}`;
}

it('keeps the exported names of every entry point', async () => {
  const entryPoints = readEntryPoints();
  const program = ts.createProgram({
    rootNames: entryPoints.map((entry) => entry.file),
    options: { ...readCompilerOptions(), noEmit: true },
  });
  const checker = program.getTypeChecker();

  const sections = entryPoints.map(({ specifier, file }) => {
    const sourceFile = program.getSourceFile(file);
    const moduleSymbol = sourceFile && checker.getSymbolAtLocation(sourceFile);
    if (!moduleSymbol) throw new Error(`${specifier}: ${file} is not a module`);
    const names = checker
      .getExportsOfModule(moduleSymbol)
      .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
      .map((symbol) => describeExport(checker, symbol));
    return [`## ${specifier} (${names.length})`, ...names].join('\n');
  });

  await expect(`${sections.join('\n\n')}\n`).toMatchFileSnapshot('./public-api.snapshot.txt');
}, 120_000);
