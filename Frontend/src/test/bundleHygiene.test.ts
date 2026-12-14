import fs from 'node:fs';
import path from 'node:path';
import { describe, it, expect } from 'vitest';

const frontendRoot = path.resolve(__dirname, '../..');
const srcRoot = path.join(frontendRoot, 'src');

function collectTsFiles(dir: string, excludeDirs: Set<string>): string[] {
  const results: string[] = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (excludeDirs.has(entry.name)) continue;
      results.push(...collectTsFiles(path.join(dir, entry.name), excludeDirs));
    } else if (/\.(ts|tsx)$/.test(entry.name)) {
      results.push(path.join(dir, entry.name));
    }
  }
  return results;
}

describe('Frontend Bundle Hygiene', () => {
  it('lazy-loads MSW mocks only inside import.meta.env.DEV in main.tsx', () => {
    const mainSource = fs.readFileSync(path.join(srcRoot, 'main.tsx'), 'utf-8');
    expect(mainSource).not.toMatch(/import\s+.*from\s+['"]@\/mocks\/browser['"]/);
    expect(mainSource).toMatch(/if\s*\(\s*import\.meta\.env\.DEV\s*\)/);
    expect(mainSource).toMatch(/import\(\s*['"]@\/mocks\/browser['"]\s*\)/);
  });

  it('keeps d3, msw, and zod out of production dependencies in package.json', () => {
    const pkg = JSON.parse(fs.readFileSync(path.join(frontendRoot, 'package.json'), 'utf-8'));
    const deps = Object.keys(pkg.dependencies ?? {});
    const devDeps = Object.keys(pkg.devDependencies ?? {});

    expect(deps).not.toContain('d3');
    expect(deps).not.toContain('@types/d3');
    expect(deps).not.toContain('msw');
    expect(deps).not.toContain('zod');
    expect(devDeps).not.toContain('d3');
    expect(devDeps).not.toContain('@types/d3');
  });

  it('does not import zod or test-only JFLL datasets in production source files', () => {
    const prodFiles = collectTsFiles(srcRoot, new Set(['test', 'mocks']));
    for (const filePath of prodFiles) {
      const content = fs.readFileSync(filePath, 'utf-8');
      expect(content, `${filePath} should not import zod`).not.toMatch(/from\s+['"]zod['"]/);
      expect(
        content,
        `${filePath} should not import test-only JFLL customer datasets`
      ).not.toMatch(/jfll(All|Inactive)?CustomersData/);
    }
  });

  it('gates DEFAULT_DEMO_PASSWORD behind import.meta.env.PROD in auth.ts', () => {
    const authSource = fs.readFileSync(path.join(srcRoot, 'types', 'auth.ts'), 'utf-8');
    expect(authSource).toMatch(/DEFAULT_DEMO_PASSWORD\s*=\s*import\.meta\.env\.PROD\s*\?\s*['"]{2}/);
  });
});
