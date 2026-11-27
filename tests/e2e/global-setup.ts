import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import path from 'node:path'

// Reset the demo database and create the seeded demo tasks so every run starts from the same state.
export default function globalSetup() {
  if (process.env.SKIP_RESEED) return
  const backend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../backend')
  execFileSync(process.env.PYTHON ?? 'python', ['-m', 'scripts.seed', '--reset'], { cwd: backend, stdio: 'inherit' })
}
