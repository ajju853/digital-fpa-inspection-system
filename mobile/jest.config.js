/** Jest runs pure-logic unit tests (outbox queue) — no RN runtime needed. */
module.exports = {
  preset: 'ts-jest',
  testEnvironment: 'node',
  roots: ['<rootDir>/__tests__'],
  globals: { 'ts-jest': { tsconfig: { strict: true, esModuleInterop: true, module: 'commonjs', target: 'ES2020' } } },
};
