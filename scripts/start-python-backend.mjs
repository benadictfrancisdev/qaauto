import { spawn } from 'node:child_process';
import path from 'node:path';
import fs from 'node:fs';

const root = process.cwd();
const windowsPython = path.join(root, '.venv', 'Scripts', 'python.exe');
const unixPython = path.join(root, '.venv', 'bin', 'python');
const python = fs.existsSync(windowsPython) ? windowsPython : fs.existsSync(unixPython) ? unixPython : 'python';
const mode = process.argv[2];
let args;

if (mode === '--check') {
  args = ['-m', 'compileall', '-q', 'qa_studio'];
} else if (mode === '--test') {
  args = ['-m', 'unittest', 'discover', '-s', 'tests_py', '-v'];
} else if (mode === '--install-browser') {
  args = ['-m', 'playwright', 'install', 'chromium'];
} else if (mode === '--auth:record') {
  args = ['-m', 'qa_studio.auth_record', ...process.argv.slice(3)];
} else {
  args = [
    '-m', 'uvicorn', 'qa_studio.main:APP',
    '--host', process.env.HOST || '127.0.0.1',
    '--port', process.env.PORT || '4171',
    ...(process.argv.includes('--reload') ? ['--reload', '--reload-dir', 'qa_studio'] : []),
  ];
}

const child = spawn(python, args, { cwd: root, env: process.env, stdio: 'inherit' });
child.on('error', (error) => {
  console.error(`Unable to start Python backend: ${error.message}`);
  process.exitCode = 1;
});
child.on('exit', (code, signal) => {
  if (signal) process.kill(process.pid, signal);
  else process.exitCode = code ?? 1;
});
