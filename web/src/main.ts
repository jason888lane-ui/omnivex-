import * as THREE from "three";
import { firebaseConfigured, getCurrentIdToken, observeAuth, signInWithGoogle, signOutCurrentUser } from "./auth";

const apiBase = (import.meta.env.VITE_OMNIVEX_API_BASE_URL ?? "").replace(/\/$/, "");
const apiUrl = (path: string) => `${apiBase}${path}`;
import "./style.css";

type Allocation = {
  strategy: "aggressive" | "passive";
  weights: Record<string, number>;
  cash_weight: number;
  rationale: string;
};

type StrategyResponse = {
  aggressive: Allocation;
  passive: Allocation;
};

const $ = <T extends HTMLElement>(id: string) => {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing required element: ${id}`);
  return element as T;
};

const apiStatus = $("api-status");
const sceneRoot = $("scene");
const sceneError = $("scene-error");
const strategyName = $("strategy-name");
const rationale = $("strategy-rationale");
const sceneTitle = $("scene-title");
const assetName = $("asset-name");
const assetWeight = $("asset-weight");
const assetDescription = $("asset-description");
const allocationList = $("allocation-list");
const passiveButton = $("passive-mode") as HTMLButtonElement;
const aggressiveButton = $("aggressive-mode") as HTMLButtonElement;

const labels: Record<string, string> = {
  broad_equity: "Broad equity",
  growth_equity: "Growth equity",
  bitcoin: "Bitcoin",
  broad_bonds: "Broad bonds",
  international_equity: "International equity",
  __cash__: "Cash reserve"
};

let profiles: StrategyResponse | null = null;
let activeStrategy: "passive" | "aggressive" = "passive";
let selectedAsset = "__overview__";
let renderer: THREE.WebGLRenderer | null = null;
let scene: THREE.Scene | null = null;
let camera: THREE.PerspectiveCamera | null = null;
let orbit: THREE.Group | null = null;
let raycaster: THREE.Raycaster | null = null;
let pointer: THREE.Vector2 | null = null;
let nodes: THREE.Mesh[] = [];
let dragging = false;
let lastX = 0;
let lastY = 0;

function readable(symbol: string): string {
  return labels[symbol] ?? symbol.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase());
}

function currentAllocation(): Allocation | null {
  return profiles?.[activeStrategy] ?? null;
}

function renderAllocationList(allocation: Allocation): void {
  const entries = Object.entries(allocation.weights).map(([symbol, weight]) => [symbol, weight] as const);
  entries.push(["__cash__", allocation.cash_weight]);
  allocationList.replaceChildren();
  for (const [symbol, weight] of entries.sort((a, b) => b[1] - a[1])) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "allocation-row";
    row.innerHTML = `<span class="allocation-name"></span><span class="allocation-bar"><i></i></span><strong></strong>`;
    row.querySelector(".allocation-name")!.textContent = readable(symbol);
    (row.querySelector(".allocation-bar i") as HTMLElement).style.width = `${weight * 100}%`;
    row.querySelector("strong")!.textContent = `${(weight * 100).toFixed(1)}%`;
    row.addEventListener("click", () => selectAsset(symbol));
    allocationList.append(row);
  }
}

function selectAsset(symbol: string): void {
  const allocation = currentAllocation();
  if (!allocation) return;
  selectedAsset = symbol;
  const weight = symbol === "__overview__" ? 1 : symbol === "__cash__" ? allocation.cash_weight : allocation.weights[symbol] ?? 0;
  assetName.textContent = symbol === "__overview__" ? "Portfolio overview" : readable(symbol);
  assetWeight.textContent = `${(weight * 100).toFixed(1)}%`;
  assetDescription.textContent = symbol === "__overview__"
    ? allocation.rationale
    : `${readable(symbol)} represents ${(weight * 100).toFixed(1)}% of this research allocation. This is a target model weight, not a current holding or trade instruction.`;
  nodes.forEach(node => {
    const key = String(node.userData?.symbol ?? "");
    const selected = key === symbol;
    const material = node.material as THREE.MeshStandardMaterial;
    material.emissiveIntensity = selected ? 0.9 : 0.25;
    node.scale.setScalar(selected ? 1.18 : 1);
  });
}

function disposeScene(): void {
  if (!orbit) return;
  orbit.traverse(object => {
    if (object instanceof THREE.Mesh) {
      object.geometry.dispose();
      const material = object.material;
      if (Array.isArray(material)) material.forEach(item => item.dispose());
      else material.dispose();
    }
  });
  orbit.clear();
  nodes = [];
}

function buildScene(allocation: Allocation): void {
  if (!scene || !orbit) return;
  disposeScene();
  const entries = Object.entries(allocation.weights);
  entries.push(["__cash__", allocation.cash_weight]);
  const count = entries.length;
  const palette = [0x68d5c1, 0x7898ff, 0xc29aff, 0xf1bd72, 0x6eb5e8, 0xb6c4d8];
  const ring = new THREE.Mesh(
    new THREE.TorusGeometry(3.15, 0.012, 8, 120),
    new THREE.MeshBasicMaterial({ color: 0x38516b, transparent: true, opacity: 0.65 })
  );
  ring.rotation.x = Math.PI / 2.2;
  orbit.add(ring);

  entries.forEach(([symbol, weight], index) => {
    const angle = (index / count) * Math.PI * 2 - Math.PI / 2;
    const radius = 2.25 + Math.min(weight, 0.6) * 1.15;
    const y = Math.sin(index * 1.7) * 0.65;
    const position = new THREE.Vector3(Math.cos(angle) * radius, y, Math.sin(angle) * radius);
    const color = palette[index % palette.length];
    const sphere = new THREE.Mesh(
      new THREE.SphereGeometry(0.17 + weight * 0.42, 32, 24),
      new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: 0.25, metalness: 0.35, roughness: 0.28 })
    );
    sphere.position.copy(position);
    sphere.userData.symbol = symbol;
    sphere.userData.weight = weight;
    orbit!.add(sphere);
    nodes.push(sphere);

    const connector = new THREE.Line(
      new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(0, 0, 0), position]),
      new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.32 })
    );
    orbit!.add(connector);
  });
  selectAsset(selectedAsset === "__overview__" ? "__overview__" : selectedAsset);
}

function initScene(): void {
  try {
    scene = new THREE.Scene();
    scene.background = new THREE.Color(0x0b101b);
    camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
    camera.position.set(0, 2.2, 8.7);
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(sceneRoot.clientWidth, sceneRoot.clientHeight);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    sceneRoot.append(renderer.domElement);
    orbit = new THREE.Group();
    scene.add(orbit);
    raycaster = new THREE.Raycaster();
    pointer = new THREE.Vector2();
    scene.add(new THREE.AmbientLight(0xffffff, 1.25));
    const keyLight = new THREE.PointLight(0x9cbcff, 35);
    keyLight.position.set(4, 5, 6);
    scene.add(keyLight);
    const rimLight = new THREE.PointLight(0x4bcab5, 18);
    rimLight.position.set(-5, -2, -4);
    scene.add(rimLight);

    const core = new THREE.Mesh(
      new THREE.SphereGeometry(0.55, 48, 36),
      new THREE.MeshPhysicalMaterial({ color: 0x182d42, emissive: 0x143e51, emissiveIntensity: 0.55, metalness: 0.7, roughness: 0.18, clearcoat: 1 })
    );
    orbit.add(core);
    const halo = new THREE.Mesh(
      new THREE.TorusGeometry(0.83, 0.012, 8, 96),
      new THREE.MeshBasicMaterial({ color: 0x68d5c1, transparent: true, opacity: 0.75 })
    );
    halo.rotation.x = Math.PI / 2;
    orbit.add(halo);

    renderer.domElement.addEventListener("pointerdown", event => {
      dragging = true;
      lastX = event.clientX;
      lastY = event.clientY;
      renderer?.domElement.setPointerCapture(event.pointerId);
    });
    renderer.domElement.addEventListener("pointerup", () => { dragging = false; });
    renderer.domElement.addEventListener("pointermove", event => {
      if (!dragging || !orbit) return;
      orbit.rotation.y += (event.clientX - lastX) * 0.006;
      orbit.rotation.x += (event.clientY - lastY) * 0.004;
      lastX = event.clientX;
      lastY = event.clientY;
    });
    renderer.domElement.addEventListener("wheel", event => {
      if (!camera) return;
      camera.position.z = THREE.MathUtils.clamp(camera.position.z + event.deltaY * 0.008, 5.5, 13);
    }, { passive: true });
    renderer.domElement.addEventListener("click", event => {
      if (!renderer || !camera || !raycaster || !pointer) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
      pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
      raycaster.setFromCamera(pointer, camera);
      const hit = raycaster.intersectObjects(nodes, false)[0];
      if (hit) selectAsset(String(hit.object.userData.symbol));
    });

    const resize = () => {
      if (!renderer || !camera) return;
      const width = sceneRoot.clientWidth;
      const height = sceneRoot.clientHeight;
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setSize(width, height);
    };
    window.addEventListener("resize", resize);
    const animate = () => {
      requestAnimationFrame(animate);
      if (orbit && !dragging) orbit.rotation.y += 0.0018;
      if (renderer && scene && camera) renderer.render(scene, camera);
    };
    animate();
  } catch {
    sceneError.hidden = false;
    sceneRoot.classList.add("scene-unavailable");
  }
}

function renderProfile(): void {
  const allocation = currentAllocation();
  if (!allocation) return;
  activeStrategy = allocation.strategy;
  passiveButton.classList.toggle("active", activeStrategy === "passive");
  aggressiveButton.classList.toggle("active", activeStrategy === "aggressive");
  sceneTitle.textContent = activeStrategy === "passive" ? "Passive architecture" : "Aggressive architecture";
  strategyName.textContent = activeStrategy === "passive" ? "Passive strategy" : "Aggressive strategy";
  rationale.textContent = allocation.rationale;
  renderAllocationList(allocation);
  selectedAsset = "__overview__";
  selectAsset("__overview__");
  buildScene(allocation);
}

async function loadStrategies(): Promise<void> {
  try {
    const response = await fetch(apiUrl("/strategies"), { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(`API returned ${response.status}`);
    profiles = await response.json() as StrategyResponse;
    apiStatus.textContent = "API CONNECTED";
    apiStatus.classList.add("connected");
    renderProfile();
  } catch {
    apiStatus.textContent = "API UNAVAILABLE";
    apiStatus.classList.remove("connected");
    strategyName.textContent = "API connection required";
    rationale.textContent = "Start the OMNIVEX API on port 8000, then refresh this console. No sample or fabricated market data is shown.";
    allocationList.innerHTML = '<p class="muted">No strategy data received.</p>';
    assetName.textContent = "Awaiting API";
    assetWeight.textContent = "—";
    assetDescription.textContent = "This console deliberately avoids displaying invented allocations or prices.";
  }
}

passiveButton.addEventListener("click", () => { if (profiles) { activeStrategy = "passive"; renderProfile(); } });
aggressiveButton.addEventListener("click", () => { if (profiles) { activeStrategy = "aggressive"; renderProfile(); } });
initScene();
void loadStrategies();


type PortfolioRecord = {
  id: string;
  name: string;
  base_currency: string;
  cash_balance: number;
  created_at: string;
};

type PortfolioPositionRecord = {
  symbol: string;
  quantity: number;
  average_cost: number;
  currency: string;
};

type PortfolioValuation = {
  base_currency: string;
  total_value: number;
  unrealized_pnl: number | null;
  valuation_complete: boolean;
  data_fresh: boolean;
  missing_symbols: string[];
};

const authStatus = $("auth-status");
const authEmail = $("auth-email");
const tenantStatus = $("tenant-status");
const signInButton = $("sign-in") as HTMLButtonElement;
const signOutButton = $("sign-out") as HTMLButtonElement;
const portfolioWorkspace = $("portfolio-workspace");
const portfolioForm = $("portfolio-form") as HTMLFormElement;
const portfolioNameInput = $("portfolio-name") as HTMLInputElement;
const portfolioCashInput = $("portfolio-cash") as HTMLInputElement;
const portfolioList = $("portfolio-list");
const portfolioMessage = $("portfolio-message");
async function loadPrivatePortfolios(): Promise<void> {
  const token = await getCurrentIdToken();
  if (!token) throw new Error("Sign in to load portfolios.");
  const response = await fetch(apiUrl("/v1/portfolios"), {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json" }
  });
  if (!response.ok) throw new Error(`Portfolio request failed (${response.status}).`);
  const portfolios = await response.json() as PortfolioRecord[];
  portfolioList.replaceChildren();

  if (portfolios.length === 0) {
    const empty = document.createElement("li");
    empty.className = "muted";
    empty.textContent = "No portfolios yet. Create the first one above.";
    portfolioList.append(empty);
    return;
  }

  for (const portfolio of portfolios) {
    const item = document.createElement("li");
    item.className = "portfolio-card";

    const heading = document.createElement("div");
    heading.className = "portfolio-card-heading";
    const name = document.createElement("strong");
    const cash = document.createElement("span");
    name.textContent = portfolio.name;
    cash.textContent = `Cash ${portfolio.base_currency} ${portfolio.cash_balance.toFixed(2)}`;
    heading.append(name, cash);

    const positionForm = document.createElement("form");
    positionForm.className = "position-entry-form";
    const symbolInput = document.createElement("input");
    symbolInput.placeholder = "Ticker (e.g. SPY)";
    symbolInput.maxLength = 20;
    symbolInput.required = true;
    symbolInput.setAttribute("aria-label", "Asset symbol");
    const quantityInput = document.createElement("input");
    quantityInput.type = "number";
    quantityInput.min = "0.00000001";
    quantityInput.step = "any";
    quantityInput.placeholder = "Quantity";
    quantityInput.required = true;
    quantityInput.setAttribute("aria-label", "Position quantity");
    const costInput = document.createElement("input");
    costInput.type = "number";
    costInput.min = "0.00000001";
    costInput.step = "any";
    costInput.placeholder = "Average cost";
    costInput.required = true;
    costInput.setAttribute("aria-label", "Average cost per unit");
    const saveButton = document.createElement("button");
    saveButton.type = "submit";
    saveButton.className = "account-button primary";
    saveButton.textContent = "SAVE POSITION";
    positionForm.append(symbolInput, quantityInput, costInput, saveButton);

    const syncButton = document.createElement("button");
    syncButton.type = "button";
    syncButton.className = "account-button";
    syncButton.textContent = "SYNC DAILY US-EQUITY PRICES";
    syncButton.addEventListener("click", async () => {
      const token = await getCurrentIdToken();
      if (!token) {
        portfolioMessage.textContent = "Sign in before syncing market data.";
        return;
      }
      syncButton.disabled = true;
      portfolioMessage.textContent = "Syncing raw valuation prices and adjusted research history from Alpaca…";
      try {
        const positionsResponse = await fetch(
          apiUrl(`/v1/portfolios/${encodeURIComponent(portfolio.id)}/positions`),
          { headers: { Authorization: `Bearer ${token}`, Accept: "application/json" } }
        );
        if (!positionsResponse.ok) throw new Error("Unable to load positions for market-data sync.");
        const positions = await positionsResponse.json() as PortfolioPositionRecord[];
        if (positions.length === 0) throw new Error("Add a position before syncing market prices.");

        const now = new Date();
        const start = new Date(now.getTime() - 400 * 24 * 60 * 60 * 1000);
        for (const position of positions) {
          for (const adjustment of ["raw", "all"]) {
            const params = new URLSearchParams({
              start: start.toISOString(),
              end: now.toISOString(),
              timeframe: "1Day",
              limit: "1000",
              adjustment
            });
            const response = await fetch(
              apiUrl(`/v1/market-data/providers/alpaca/${encodeURIComponent(position.symbol)}/sync?${params.toString()}`),
              {
                method: "POST",
                headers: { Authorization: `Bearer ${token}`, Accept: "application/json" }
              }
            );
            if (!response.ok) {
              const body = await response.json().catch(() => ({})) as { detail?: string };
              throw new Error(body.detail ?? `Price sync failed for ${position.symbol} (${response.status}).`);
            }
          }
        }

        portfolioMessage.textContent = "Market-data sync completed.";
        await loadPortfolioDetails(portfolio.id, positionsList, valuationText);
      } catch (error) {
        portfolioMessage.textContent = error instanceof Error ? error.message : "Market-data sync failed.";
      } finally {
        syncButton.disabled = false;
      }
    });

    const recommendationActions = document.createElement("div");
    recommendationActions.className = "recommendation-actions";
    const recommendationPanel = document.createElement("div");
    recommendationPanel.className = "recommendation-panel";
    recommendationPanel.setAttribute("aria-live", "polite");

    for (const strategy of ["aggressive", "passive"] as const) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "account-button";
      button.textContent = strategy === "aggressive" ? "RUN AGGRESSIVE AGENT" : "RUN PASSIVE AGENT";
      button.addEventListener("click", async () => {
        const token = await getCurrentIdToken();
        if (!token) {
          portfolioMessage.textContent = "Sign in before requesting a recommendation.";
          return;
        }
        button.disabled = true;
        recommendationPanel.textContent = `Calculating ${strategy} research allocation…`;
        try {
          const response = await fetch(
            apiUrl(`/v1/portfolios/${encodeURIComponent(portfolio.id)}/recommendations/${strategy}`),
            { headers: { Authorization: `Bearer ${token}`, Accept: "application/json" } }
          );
          if (!response.ok) {
            const body = await response.json().catch(() => ({})) as { detail?: string };
            throw new Error(body.detail ?? `Recommendation failed (${response.status}).`);
          }
          const data = await response.json() as {
            audit_event_id: string;
            history: { observations: number };
            recommendation: {
              strategy: string;
              recommended_weights: Record<string, number>;
              recommended_cash_weight: number;
              optimization: {
                expected_return: number;
                volatility: number;
                sharpe_ratio: number | null;
                converged: boolean;
              };
              sentinel: { approved: boolean; violations: string[]; observed_drawdown: number; requested_turnover: number };
            };
          };
          const result = data.recommendation;
          recommendationPanel.replaceChildren();
          const title = document.createElement("strong");
          title.textContent = `${result.strategy.toUpperCase()} RESEARCH ALLOCATION`;
          const metrics = document.createElement("p");
          metrics.textContent = `Historical expected return ${(result.optimization.expected_return * 100).toFixed(1)}% · Volatility ${(result.optimization.volatility * 100).toFixed(1)}% · ${data.history.observations} daily prices`;
          const weights = document.createElement("ul");
          for (const [symbol, weight] of Object.entries(result.recommended_weights)) {
            const row = document.createElement("li");
            row.textContent = `${symbol}: ${(weight * 100).toFixed(1)}%`;
            weights.append(row);
          }
          const cash = document.createElement("p");
          cash.textContent = `Cash reserve: ${(result.recommended_cash_weight * 100).toFixed(1)}%`;
          const sentinel = document.createElement("p");
          sentinel.textContent = result.sentinel.approved
            ? `SENTINEL: proposal passed configured risk checks · observed drawdown ${(result.sentinel.observed_drawdown * 100).toFixed(1)}%`
            : `SENTINEL: proposal blocked · ${result.sentinel.violations.join(", ")}`;
          const audit = document.createElement("small");
          audit.textContent = `Audit record: ${data.audit_event_id}`;
          const disclaimer = document.createElement("p");
          disclaimer.textContent = "Historical research only. No trade or order was submitted.";
          recommendationPanel.append(title, metrics, weights, cash, sentinel, audit, disclaimer);
        } catch (error) {
          recommendationPanel.textContent = error instanceof Error ? error.message : "Recommendation failed.";
        } finally {
          button.disabled = false;
        }
      });
      recommendationActions.append(button);
    }

    const walkForwardButton = document.createElement("button");
    walkForwardButton.type = "button";
    walkForwardButton.className = "account-button";
    walkForwardButton.textContent = "RUN WALK-FORWARD VALIDATION";
    const walkForwardPanel = document.createElement("div");
    walkForwardPanel.className = "recommendation-panel";
    walkForwardPanel.setAttribute("aria-live", "polite");
    walkForwardButton.addEventListener("click", async () => {
      const token = await getCurrentIdToken();
      if (!token) {
        portfolioMessage.textContent = "Sign in before running forecast validation.";
        return;
      }
      walkForwardButton.disabled = true;
      walkForwardPanel.textContent = "Evaluating rolling forecasts against held-out adjusted price history…";
      try {
        const response = await fetch(
          apiUrl(`/v1/portfolios/${encodeURIComponent(portfolio.id)}/forecast/walk-forward`),
          {
            method: "POST",
            headers: {
              Authorization: `Bearer ${token}`,
              "Content-Type": "application/json",
              Accept: "application/json"
            },
            body: JSON.stringify({
              method: "historical_mean",
              training_window: 252,
              test_window: 21
            })
          }
        );
        if (!response.ok) {
          const body = await response.json().catch(() => ({})) as { detail?: string };
          throw new Error(body.detail ?? `Walk-forward validation failed (${response.status}).`);
        }
        const data = await response.json() as {
          method: string;
          history: { observations: number; start: string; end: string; symbols: string[] };
          aggregate: {
            mean_absolute_error: number;
            root_mean_squared_error: number;
            directional_accuracy: number;
            mae_skill_vs_zero_baseline: number | null;
          };
          assets: Record<string, {
            mean_absolute_error: number;
            root_mean_squared_error: number;
            directional_accuracy: number;
            mae_skill_vs_zero_baseline: number | null;
          }>;
        };
        walkForwardPanel.replaceChildren();
        const title = document.createElement("strong");
        title.textContent = "WALK-FORWARD OUT-OF-SAMPLE RESULTS";
        const context = document.createElement("p");
        context.textContent = `${data.method.replaceAll("_", " ").toUpperCase()} · ${data.history.observations} aligned daily prices · ${data.history.start.slice(0, 10)} to ${data.history.end.slice(0, 10)} · 252-day training / 21-day test`;
        const metrics = document.createElement("ul");
        for (const [symbol, result] of Object.entries(data.assets)) {
          const row = document.createElement("li");
          const skill = result.mae_skill_vs_zero_baseline === null
            ? "N/A"
            : `${(result.mae_skill_vs_zero_baseline * 100).toFixed(1)}% vs zero baseline`;
          row.textContent = `${symbol}: MAE ${(result.mean_absolute_error * 100).toFixed(3)}% · RMSE ${(result.root_mean_squared_error * 100).toFixed(3)}% · direction ${(result.directional_accuracy * 100).toFixed(1)}% · skill ${skill}`;
          metrics.append(row);
        }
        const aggregate = document.createElement("p");
        aggregate.textContent = `Combined: MAE ${(data.aggregate.mean_absolute_error * 100).toFixed(3)}% · RMSE ${(data.aggregate.root_mean_squared_error * 100).toFixed(3)}% · directional accuracy ${(data.aggregate.directional_accuracy * 100).toFixed(1)}%`;
        const disclaimer = document.createElement("p");
        disclaimer.textContent = "Historical-mean baseline only. Diagnostic, not a buy/sell signal or evidence of future profitability. No orders submitted.";
        walkForwardPanel.append(title, context, metrics, aggregate, disclaimer);
      } catch (error) {
        walkForwardPanel.textContent = error instanceof Error ? error.message : "Walk-forward validation failed.";
      } finally {
        walkForwardButton.disabled = false;
      }
    });
    recommendationActions.append(walkForwardButton);

    const positionsHeading = document.createElement("span");
    positionsHeading.className = "positions-heading";
    positionsHeading.textContent = "POSITIONS";
    const positionsList = document.createElement("ul");
    positionsList.className = "position-list";
    const valuationText = document.createElement("p");
    valuationText.className = "portfolio-valuation";
    valuationText.textContent = "Loading stored market prices…";

    positionForm.addEventListener("submit", async event => {
      event.preventDefault();
      const symbol = symbolInput.value.trim().toUpperCase();
      const quantity = Number(quantityInput.value);
      const averageCost = Number(costInput.value);
      if (!symbol || !Number.isFinite(quantity) || quantity <= 0 ||
          !Number.isFinite(averageCost) || averageCost <= 0) {
        portfolioMessage.textContent = "Enter a valid symbol, positive quantity, and positive average cost.";
        return;
      }
      const token = await getCurrentIdToken();
      if (!token) {
        portfolioMessage.textContent = "Sign in before saving a position.";
        return;
      }
      saveButton.disabled = true;
      portfolioMessage.textContent = `Saving ${symbol}…`;
      try {
        const response = await fetch(
          apiUrl(`/v1/portfolios/${encodeURIComponent(portfolio.id)}/positions/${encodeURIComponent(symbol)}`),
          {
            method: "PUT",
            headers: {
              Authorization: `Bearer ${token}`,
              "Content-Type": "application/json",
              Accept: "application/json"
            },
            body: JSON.stringify({
              quantity,
              average_cost: averageCost,
              currency: portfolio.base_currency
            })
          }
        );
        if (!response.ok) {
          const body = await response.json().catch(() => ({})) as { detail?: string };
          throw new Error(body.detail ?? `Position save failed (${response.status}).`);
        }
        portfolioMessage.textContent = `${symbol} position saved.`;
        await loadPortfolioDetails(portfolio.id, positionsList, valuationText);
      } catch (error) {
        portfolioMessage.textContent = error instanceof Error ? error.message : "Position save failed.";
      } finally {
        saveButton.disabled = false;
      }
    });

    item.append(heading, positionForm, syncButton, recommendationActions, recommendationPanel, walkForwardPanel, positionsHeading, positionsList, valuationText);
    portfolioList.append(item);
    void loadPortfolioDetails(portfolio.id, positionsList, valuationText).catch(error => {
      valuationText.textContent = error instanceof Error ? error.message : "Unable to load portfolio valuation.";
    });
  }
}

async function loadPortfolioDetails(
  portfolioId: string,
  positionsList: HTMLUListElement,
  valuationText: HTMLParagraphElement
): Promise<void> {
  const token = await getCurrentIdToken();
  if (!token) throw new Error("Sign in to load portfolio details.");
  const headers = { Authorization: `Bearer ${token}`, Accept: "application/json" };
  const [positionsResponse, valuationResponse] = await Promise.all([
    fetch(apiUrl(`/v1/portfolios/${encodeURIComponent(portfolioId)}/positions`), { headers }),
    fetch(apiUrl(`/v1/portfolios/${encodeURIComponent(portfolioId)}/valuation`), { headers })
  ]);
  if (!positionsResponse.ok || !valuationResponse.ok) {
    throw new Error("Portfolio details could not be loaded.");
  }
  const positions = await positionsResponse.json() as PortfolioPositionRecord[];
  const valuation = await valuationResponse.json() as PortfolioValuation;
  positionsList.replaceChildren();

  if (positions.length === 0) {
    const empty = document.createElement("li");
    empty.textContent = "No positions recorded.";
    positionsList.append(empty);
  } else {
    for (const position of positions) {
      const row = document.createElement("li");
      row.textContent = `${position.symbol} · ${position.quantity} units · ${position.currency} ${position.average_cost.toFixed(2)} avg cost`;
      positionsList.append(row);
    }
  }

  if (!valuation.valuation_complete) {
    valuationText.textContent = `Valuation incomplete. Missing raw prices: ${valuation.missing_symbols.join(", ")}`;
  } else {
    const pnl = valuation.unrealized_pnl === null
      ? "P/L unavailable"
      : `Unrealized P/L ${valuation.base_currency} ${valuation.unrealized_pnl.toFixed(2)}`;
    const freshness = valuation.data_fresh ? "FRESH DATA" : "STALE DATA";
    valuationText.textContent = `Portfolio value ${valuation.base_currency} ${valuation.total_value.toFixed(2)} · ${pnl} · ${freshness}`;
  }
}

async function verifyTenantAccess(user: import("firebase/auth").User): Promise<void> {
  authStatus.textContent = "VERIFYING TENANT ACCESS";
  authEmail.textContent = user.email ?? user.uid;
  tenantStatus.textContent = "Checking the signed identity token and active tenant membership.";
  signInButton.hidden = true;
  signOutButton.hidden = false;

  const token = await user.getIdToken();
  const response = await fetch(apiUrl("/v1/me"), {
    headers: { Authorization: `Bearer ${token}`, Accept: "application/json" }
  });

  if (response.status === 403) {
    const body = await response.json().catch(() => ({})) as { detail?: string };
    authStatus.textContent = "TENANT ACCESS NOT READY";
    tenantStatus.textContent = body.detail?.includes("identity claims")
      ? "Your identity is signed in, but an operator must provision the OMNIVEX tenant claim."
      : "Your identity is signed in, but no active OMNIVEX tenant membership was found.";
    portfolioWorkspace.hidden = true;
    return;
  }

  if (response.status === 503) {
    authStatus.textContent = "API IDENTITY CONFIGURATION REQUIRED";
    tenantStatus.textContent = "The backend identity issuer, audience, or signing-key configuration is missing.";
    portfolioWorkspace.hidden = true;
    return;
  }

  if (!response.ok) {
    authStatus.textContent = "TENANT VERIFICATION FAILED";
    tenantStatus.textContent = `The API rejected tenant verification (${response.status}).`;
    portfolioWorkspace.hidden = true;
    return;
  }

  const principal = await response.json() as { tenant_id: string };
  authStatus.textContent = "TENANT ACCESS VERIFIED";
  tenantStatus.textContent = `Authorized tenant: ${principal.tenant_id}`;
  portfolioWorkspace.hidden = false;
  await loadPrivatePortfolios();
}

if (!firebaseConfigured) {
  authStatus.textContent = "AUTHENTICATION NOT CONFIGURED";
  tenantStatus.textContent = "Copy web/.env.example to web/.env.local, add the Firebase web app settings, and restart the frontend.";
  signInButton.disabled = true;
  signInButton.title = "Firebase web configuration is required";
  portfolioWorkspace.hidden = true;
} else {
  signInButton.addEventListener("click", async () => {
    signInButton.disabled = true;
    authStatus.textContent = "OPENING GOOGLE SIGN-IN";
    try {
      await signInWithGoogle();
    } catch (error) {
      authStatus.textContent = "SIGN-IN FAILED";
      tenantStatus.textContent = error instanceof Error ? error.message : "Google sign-in could not be completed.";
    } finally {
      signInButton.disabled = false;
    }
  });

  signOutButton.addEventListener("click", async () => {
    try {
      await signOutCurrentUser();
    } catch (error) {
      tenantStatus.textContent = error instanceof Error ? error.message : "Sign-out failed.";
    }
  });

  observeAuth(user => {
    if (!user) {
      authStatus.textContent = "SIGNED OUT";
      authEmail.textContent = "No account signed in";
      tenantStatus.textContent = "Sign in with Google. Private features remain unavailable until tenant membership is provisioned.";
      signInButton.hidden = false;
      signOutButton.hidden = true;
      portfolioWorkspace.hidden = true;
      return;
    }

    void verifyTenantAccess(user).catch(error => {
      authStatus.textContent = "API CONNECTION FAILED";
      tenantStatus.textContent = error instanceof Error ? error.message : "Unable to verify tenant access.";
      portfolioWorkspace.hidden = true;
    });
  });
}

portfolioForm.addEventListener("submit", async event => {
  event.preventDefault();
  const name = portfolioNameInput.value.trim();
  if (!name) {
    portfolioMessage.textContent = "Enter a portfolio name.";
    return;
  }

  const cashBalance = Number(portfolioCashInput.value);
  if (!Number.isFinite(cashBalance) || cashBalance < 0) {
    portfolioMessage.textContent = "Enter a valid non-negative starting cash balance.";
    return;
  }
  const token = await getCurrentIdToken();
  if (!token) {
    portfolioMessage.textContent = "Sign in before creating a portfolio.";
    return;
  }

  const submitButton = portfolioForm.querySelector("button[type='submit']") as HTMLButtonElement;
  submitButton.disabled = true;
  portfolioMessage.textContent = "Creating portfolio…";
  try {
    const response = await fetch(apiUrl("/v1/portfolios"), {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "application/json"
      },
      body: JSON.stringify({ name, base_currency: "USD", cash_balance: cashBalance })
    });

    if (!response.ok) {
      const body = await response.json().catch(() => ({})) as { detail?: string };
      throw new Error(body.detail ?? `Portfolio creation failed (${response.status}).`);
    }

    portfolioNameInput.value = "";
    portfolioMessage.textContent = "Portfolio created.";
    await loadPrivatePortfolios();
  } catch (error) {
    portfolioMessage.textContent = error instanceof Error ? error.message : "Portfolio creation failed.";
  } finally {
    submitButton.disabled = false;
  }
});
