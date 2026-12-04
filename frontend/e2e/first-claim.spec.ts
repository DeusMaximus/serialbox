/**
 * The first claim, for real (#90): a browser fills the real setup form and the
 * real API claims an empty instance with it. Every other spec runs on an
 * instance the `setup` project claimed through the recovery command
 * (`auth.setup.ts`), and `setup.spec.ts` answers the form's request in the
 * page, so this is the one place the two halves meet.
 *
 * The setup token is printed to the API's log at every unclaimed start, and
 * nowhere else. So this spec starts an API of its own and reads the token from
 * that process's output, the way an operator reads `docker compose logs api`.
 * Nothing in the product makes the token readable for it.
 *
 * It shares nothing with the rest of the suite. It has its own database (the
 * suite's, named with `_first_claim` after it, dropped and created empty, then
 * migrated), its own API process and its own Vite server, each on a port the
 * system hands out. The instance every other spec uses is never touched, so the
 * spec runs in a project of its own with no dependency either way, in any order
 * against `setup`, and the same on a second run against a database an earlier
 * run claimed. The database is dropped again when the spec ends.
 */
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { expect, test, type Locator, type Page } from "@playwright/test";

import { ADMIN_REFERENCE_CURRENCY } from "./api";

test.use({ storageState: { cookies: [], origins: [] } });

const FRONTEND = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const BACKEND = path.join(FRONTEND, "..", "backend");

const NAME = "e2e-first-claim";
const PASSWORD = "e2e-first-claim-password";
/** Not the currency the `setup` project claims with (`E2E_REFERENCE_CURRENCY`,
 *  which a run may set to either of these), so a value that came from anywhere
 *  but this form would not pass for it. */
const CURRENCY = ADMIN_REFERENCE_CURRENCY.toUpperCase() === "NZD" ? "CHF" : "NZD";

/**
 * The spec's own database, through the backend's own settings: the database the
 * API would use (`DATABASE_URL`, or the one the `POSTGRES_*` values assemble),
 * with `_first_claim` after its name.
 *
 * - `create` drops it if it is there and creates it empty, then prints its URL;
 * - `read` prints the tenant's stored reference currency and every
 *   administrator's sign-in name, as JSON;
 * - `drop` drops it.
 *
 * Run in the backend's environment (`uv run`), so the URL is never assembled
 * twice and no Postgres client joins the frontend's dependencies.
 */
const DATABASE_SCRIPT = `
import asyncio, json, sys
from sqlalchemy import NullPool, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from app.config import get_settings

base = make_url(get_settings().database_url)
own = base.set(database=base.database + "_first_claim")

async def main(action):
    if action in ("create", "drop"):
        quoted = '"' + own.database.replace('"', '""') + '"'
        engine = create_async_engine(
            base.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool
        )
        async with engine.connect() as conn:
            await conn.exec_driver_sql("DROP DATABASE IF EXISTS " + quoted + " WITH (FORCE)")
            if action == "create":
                await conn.exec_driver_sql("CREATE DATABASE " + quoted)
        await engine.dispose()
        if action == "create":
            print(own.render_as_string(hide_password=False))
        return
    engine = create_async_engine(own, poolclass=NullPool)
    async with engine.connect() as conn:
        currencies = (await conn.execute(text("SELECT reference_currency FROM tenant_settings"))).scalars().all()
        administrators = (await conn.execute(text(
            "SELECT p.login_name FROM principal p JOIN membership m ON m.principal_id = p.id "
            "WHERE m.role = 'administrator' ORDER BY p.login_name"
        ))).scalars().all()
    await engine.dispose()
    print(json.dumps({"reference_currencies": list(currencies), "administrators": list(administrators)}))

asyncio.run(main(sys.argv[1]))
`;

function database(action: "create" | "read" | "drop"): string {
  return execFileSync("uv", ["run", "python", "-c", DATABASE_SCRIPT, action], {
    cwd: BACKEND,
    encoding: "utf8",
    // Its error output only in the error a failure throws.
    stdio: ["ignore", "pipe", "pipe"],
  }).trim();
}

type Stored = { reference_currencies: (string | null)[]; administrators: string[] };

function stored(): Stored {
  return JSON.parse(database("read")) as Stored;
}

/** A port nothing is listening on, from the system. */
async function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address() as net.AddressInfo;
      server.close(() => resolve(port));
    });
  });
}

/** A process this spec started, with everything it wrote to either stream. */
type Started = { child: ChildProcess; output: () => string };

function start(command: string, args: string[], cwd: string, env: NodeJS.ProcessEnv): Started {
  const child = spawn(command, args, { cwd, env: { ...process.env, ...env } });
  let output = "";
  child.stdout?.on("data", (chunk: Buffer) => (output += chunk.toString("utf8")));
  child.stderr?.on("data", (chunk: Buffer) => (output += chunk.toString("utf8")));
  return { child, output: () => output };
}

async function stop(started: Started | undefined): Promise<void> {
  if (!started || started.child.exitCode !== null || started.child.signalCode !== null) return;
  const exited = new Promise<void>((resolve) => started.child.once("exit", () => resolve()));
  started.child.kill("SIGTERM");
  const timer = setTimeout(() => started.child.kill("SIGKILL"), 10_000);
  await exited;
  clearTimeout(timer);
}

/** Wait until `url` answers, or say what the process wrote if it never does. */
async function waitFor(url: string, started: Started, what: string): Promise<void> {
  const deadline = Date.now() + 60_000;
  while (Date.now() < deadline) {
    if (started.child.exitCode !== null) break;
    try {
      if ((await fetch(url)).ok) return;
    } catch {
      // Not listening yet.
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`${what} did not answer at ${url}. Its output:\n${masked(started.output())}`);
}

/** The setup token's line, by its shape and not its sentence (as CI's packaged
 *  stack and `deployment_gate.py` read it): the token alone on its line. */
const TOKEN_LINE = /^[ \t]+([A-Za-z0-9_-]{40,})[ \t]*$/gm;

/** The API's output with the token's line masked, for a failure message. */
function masked(output: string): string {
  return output.replace(TOKEN_LINE, "      <the setup token>");
}

/** A field by the text its label starts with, as `setup.spec.ts` finds them:
 *  the label also holds the hint, and "Password" is inside "Confirm password". */
function field(page: Page, name: string): Locator {
  return page.locator("label").filter({ hasText: new RegExp(`^${name}`) });
}

let api: Started | undefined;
let web: Started | undefined;
let app = "";

test.beforeAll(async () => {
  // An empty database, migrated, and the API and Vite to start: more than the
  // default 30 seconds on a slow runner.
  test.setTimeout(180_000);
  const url = database("create");
  execFileSync("uv", ["run", "alembic", "upgrade", "head"], {
    cwd: BACKEND,
    env: { ...process.env, DATABASE_URL: url },
    stdio: ["ignore", "pipe", "pipe"],
  });

  const apiPort = await freePort();
  api = start(
    "uv",
    [
      "run",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(apiPort),
      "--no-proxy-headers",
    ],
    BACKEND,
    { DATABASE_URL: url },
  );
  await waitFor(`http://127.0.0.1:${apiPort}/healthz`, api, "The spec's own API");

  // Vite reads both ports from the environment (devPorts.ts): its own, and the
  // API its /api proxy forwards to.
  const webPort = await freePort();
  web = start(
    process.execPath,
    [path.join(FRONTEND, "node_modules", "vite", "bin", "vite.js")],
    FRONTEND,
    { DEV_API_PORT: String(apiPort), DEV_WEB_PORT: String(webPort) },
  );
  app = `http://localhost:${webPort}`;
  await waitFor(app, web, "The spec's own Vite server");
});

test.afterAll(async () => {
  test.setTimeout(60_000);
  await stop(web);
  await stop(api);
  database("drop");
});

test("an empty instance is claimed through the real setup form, with the currency chosen there", async ({
  page,
}) => {
  expect(CURRENCY).not.toBe(ADMIN_REFERENCE_CURRENCY.toUpperCase());

  // The token was printed before the API answered its health check.
  const tokens = [...api!.output().matchAll(TOKEN_LINE)].map((match) => match[1]);
  expect(tokens, `no setup token in the API's output:\n${masked(api!.output())}`).toHaveLength(1);

  // Empty: nobody to sign in as, and no currency until a claim chooses one.
  expect(stored()).toEqual({ reference_currencies: [null], administrators: [] });
  const before = await page.request.get(`${app}/api/auth/session`);
  expect(before.status(), await before.text()).toBe(200);
  expect(await before.json()).toMatchObject({ state: "unclaimed", first_claim: true });

  await page.goto(app);
  await expect(page.getByRole("heading", { name: "Set up Serialbox" })).toBeVisible();
  await field(page, "Setup token").locator("input").fill(tokens[0]);
  await field(page, "Sign-in name").locator("input").fill(NAME);
  await field(page, "Password").locator("input").fill(PASSWORD);
  await field(page, "Confirm password").locator("input").fill(PASSWORD);
  await field(page, "Reference currency").locator("select").selectOption(CURRENCY);
  const claim = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/auth/setup",
  );
  await page.getByRole("button", { name: "Create administrator" }).click();

  // The form sent what it was given, and the API took it: each layer is named
  // here, so a failure says which one refused.
  const response = await claim;
  // Only these two, so a failure's report never prints the token.
  const { login_name, reference_currency } = response.request().postDataJSON() as Record<
    string,
    unknown
  >;
  expect({ login_name, reference_currency }).toEqual({
    login_name: NAME,
    reference_currency: CURRENCY,
  });
  expect(response.status(), await response.text()).toBe(200);

  // Signed in, as the administrator the form named.
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  await expect(page.getByTestId("identity")).toHaveText(NAME);
  const after = await page.request.get(`${app}/api/auth/session`);
  expect(after.status(), await after.text()).toBe(200);
  expect(await after.json()).toMatchObject({ state: "signed_in", login_name: NAME });

  // And the currency the form chose is the one stored.
  expect(stored()).toEqual({ reference_currencies: [CURRENCY], administrators: [NAME] });
});
