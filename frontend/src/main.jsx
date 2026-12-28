import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserProvider, Contract, toQuantity } from "ethers";
import "./style.css";

async function api(path, options) {
  const response = await fetch("/api" + path, options);
  const data = await response.json();
  if (!response.ok)
    throw new Error(typeof data.detail === "string" ? data.detail : "Некоректний запит");
  return data;
}

function Icon({ type }) {
  const paths = {
    image: (
      <>
        <rect x="3" y="3" width="18" height="18" rx="3" />
        <circle cx="8" cy="8" r="1.5" />
        <path d="m3 17 6-6 4 4 3-3 5 5" />
      </>
    ),
    shield: (
      <>
        <path d="M12 3 4 6v5c0 5 3 8 8 10 5-2 8-5 8-10V6z" />
        <path d="m9 12 2 2 4-4" />
      </>
    ),
    clock: (
      <>
        <circle cx="12" cy="12" r="9" />
        <path d="M12 7v5l3 2" />
      </>
    ),
    model: (
      <>
        <rect x="5" y="5" width="14" height="14" rx="3" />
        <path d="M9 1v4m6-4v4M9 19v4m6-4v4M1 9h4m-4 6h4m14-6h4m-4 6h4" />
        <rect x="10" y="10" width="4" height="4" rx="1" />
      </>
    ),
    wallet: (
      <>
        <rect x="3" y="5" width="18" height="14" rx="3" />
        <path d="M16 10h5v4h-5a2 2 0 0 1 0-4z" />
      </>
    ),
    upload: (
      <>
        <path d="M12 16V4m-5 5 5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
      </>
    ),
    arrow: <path d="M5 12h14m-5-5 5 5-5 5" />,
  };
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[type]}
    </svg>
  );
}

function Notice({ children, error = false }) {
  return (
    <div role={error ? "alert" : "status"} className={"notice " + (error ? "error" : "")}>
      {children}
    </div>
  );
}
function Card({ title, subtitle, children }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {subtitle && <p className="muted">{subtitle}</p>}
      {children}
    </section>
  );
}
function Hash({ label, value }) {
  return (
    <div className="hash">
      <span>{label}</span>
      <code>{value}</code>
    </div>
  );
}

const statuses = ["Зареєстровано", "Перевірено", "Пошкоджено — очікуємо оракул", "Відновлено", "Відновлення неуспішне"];
const displayError = (e) => e.code === "ACTION_REJECTED" || e.code === 4001
  ? "Ви відхилили транзакцію в гаманці." : e.shortMessage || e.message || String(e);
const short = (s) => s ? s.slice(0, 10) + "…" + s.slice(-6) : "—";

function TxLink({ hash, config, compact = false }) {
  return hash && <a className="tx-link" href={config?.explorer ? config.explorer + hash : "/api/transactions/" + hash}
    target="_blank" rel="noreferrer" title={hash}>{compact ? short(hash) : hash} ↗</a>;
}

function FilePicker({ file, setFile, disabled }) {
  const input = useRef(null);
  const [preview, setPreview] = useState("");
  useEffect(() => {
    if (!file) { setPreview(""); return; }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return <>
    <input ref={input} type="file" accept="image/png,image/jpeg" hidden onChange={e => setFile(e.target.files[0] || null)} />
    <button className="drop" onClick={() => input.current.click()} disabled={disabled}>
      {preview ? <img src={preview} alt="Зображення" /> : <Icon type="upload" />}
      <strong>{file?.name || "Обрати зображення"}</strong>
      <span>PNG / JPEG · 32 × 32 px · до 1 МБ</span>
    </button>
  </>;
}

async function upload(path, file) {
  const form = new FormData();
  form.append("file", file);
  return api(path, { method: "POST", body: form });
}

function App() {
  const [config, setConfig] = useState(null);
  const [wallet, setWallet] = useState(null);
  const [page, setPage] = useState("images");
  const [cid, setCid] = useState("");
  const [original, setOriginal] = useState(null);
  const [candidate, setCandidate] = useState(null);
  const [registration, setRegistration] = useState(null);
  const [record, setRecord] = useState(null);
  const [verification, setVerification] = useState(null);
  const [integrity, setIntegrity] = useState(null);
  const [report, setReport] = useState(null);
  const [audit, setAudit] = useState(null);
  const [models, setModels] = useState(null);
  const [registered, setRegistered] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tx, setTx] = useState(null);
  const [networkError, setNetworkError] = useState("");

  useEffect(() => {
    api("/config").then(setConfig).catch(e => setNetworkError(displayError(e)));
    if (!window.ethereum) return;
    function reset() { setWallet(null); setTx(null); setPage("images"); }
    window.ethereum.on("accountsChanged", reset);
    window.ethereum.on("chainChanged", reset);
    return () => {
      window.ethereum.removeListener("accountsChanged", reset);
      window.ethereum.removeListener("chainChanged", reset);
    };
  }, []);

  async function connect() {
    setError(""); setNetworkError("");
    try {
      if (!window.ethereum) throw new Error("Встановіть MetaMask.");
      const cfg = await api("/config");
      setConfig(cfg);
      await window.ethereum.request({ method: "eth_requestAccounts" });
      let provider = new BrowserProvider(window.ethereum);
      if ((await provider.getNetwork()).chainId !== BigInt(cfg.chainId)) {
        const chainId = toQuantity(cfg.chainId);
        try {
          await window.ethereum.request({ method: "wallet_switchEthereumChain", params: [{ chainId }] });
        } catch (e) {
          if (e.code !== 4902 || cfg.chainId !== 31337) throw new Error("Перемкніть гаманець на " + cfg.networkName);
          await window.ethereum.request({ method: "wallet_addEthereumChain", params: [{
            chainId, chainName: "Hardhat Local", rpcUrls: ["http://127.0.0.1:8545"],
            nativeCurrency: { name: "Ether", symbol: "ETH", decimals: 18 }
          }] });
        }
        provider = new BrowserProvider(window.ethereum);
        if ((await provider.getNetwork()).chainId !== BigInt(cfg.chainId)) throw new Error("Неправильна мережа.");
      }
      const signer = await provider.getSigner();
      const address = await signer.getAddress();
      const contract = new Contract(cfg.address, cfg.abi, signer);
      const admin = await contract.hasRole(await contract.DEFAULT_ADMIN_ROLE(), address);
      setWallet({ address, contract, admin });
      setPage(admin ? "models" : "images");
    } catch (e) { setNetworkError(displayError(e)); }
  }

  async function run(fn) {
    setBusy(true); setError("");
    try { await fn(); } catch (e) { setError(displayError(e)); }
    finally { setBusy(false); }
  }
  async function transact(call) {
    if (!wallet || !config) throw new Error("Підключіть гаманець.");
    const chain = await window.ethereum.request({ method: "eth_chainId" });
    const accounts = await window.ethereum.request({ method: "eth_accounts" });
    if (BigInt(chain) !== BigInt(config.chainId) || accounts[0]?.toLowerCase() !== wallet.address.toLowerCase()) {
      setWallet(null); throw new Error("Мережа або акаунт змінилися. Підключіться знову.");
    }
    setTx({ text: "Очікування підпису в MetaMask…" });
    try {
      const pending = await call(wallet.contract);
      setTx({ text: "Транзакція надіслана. Очікування підтвердження…", hash: pending.hash });
      const receipt = await pending.wait();
      if (receipt.status !== 1) throw new Error("Транзакцію не виконано.");
      setTx({ text: "Транзакцію підтверджено", hash: receipt.hash });
      return receipt;
    } catch (e) {
      setTx({ text: displayError(e), error: true }); throw e;
    }
  }

  const loadRecord = async (id = cid) => setRecord(await api("/images/" + encodeURIComponent(id)));
  async function loadModels() {
    setModels(await api("/models/current"));
    setRegistered(await api("/models/registered"));
  }
  const loadAudit = async () => setAudit(await api("/audit"));
  const loadDecision = async () => {
    setReport(null);
    setReport(await api("/decisions/" + encodeURIComponent(cid)));
  };
  useEffect(() => {
    setError("");
    if (page === "models" && wallet?.admin) run(loadModels);
    if (page === "audit") run(loadAudit);
  }, [page, wallet]);
  useEffect(() => {
    if (record?.status !== 2 || !cid) return;
    const timer = setInterval(() => loadRecord(cid).catch(e => setError(displayError(e))), 2500);
    return () => clearInterval(timer);
  }, [record?.status, cid]);
  function changeCid(value) {
    setCid(value.trim()); setRecord(null); setReport(null); setIntegrity(null); setVerification(null);
  }
  async function registerImage() {
    const data = await upload("/images/register", original);
    setRegistration(data);
    changeCid(data.cid);
    await transact(c => c.registerImage(data.cid, data.merkleRoot, wallet.address));
    await loadRecord(data.cid);
  }
  async function verify() {
    const data = await upload("/images/" + encodeURIComponent(cid) + "/verify", candidate);
    setVerification(data);
    await transact(c => c.verifyMerkleProof(cid, data.proof, data.leaf));
    await loadRecord();
  }
  async function registerModels() {
    const info = await api("/models/current");
    const flags = await api("/models/registered");
    for (const [key, hash] of Object.entries(info)) {
      if (!flags[key]) await transact(c => c.registerModel(hash));
    }
    await loadModels();
  }
  const nav = wallet?.admin
    ? [["models", "model", "Моделі"], ["images", "image", "Зображення"], ["decision", "shield", "Рішення моделі"], ["audit", "clock", "Аудит"]]
    : [["images", "image", "Зображення"], ["decision", "shield", "Рішення моделі"], ["audit", "clock", "Аудит"]];
  const cidForm = (action, label) => <div className="search">
    <input value={cid} onChange={e => changeCid(e.target.value)} placeholder="CID оригіналу" aria-label="CID оригіналу" disabled={busy}/>
    <button className="secondary" disabled={!cid || busy} onClick={() => run(action)}>{label}</button>
  </div>;

  return <div className="layout">
    <aside>
      <div className="brand"><div className="brandmark"><Icon type="shield"/></div><div>Image Integrity<small>Blockchain · ML</small></div></div>
      <div className="role-label">РОЛЬ</div>
      <div className="role-switch"><button className="selected" disabled>{wallet ? wallet.admin ? "Адміністратор" : "Користувач" : "Гість"}</button></div>
      <nav>{nav.map(([key, icon, name]) => <button key={key} className={page === key ? "active" : ""} onClick={() => setPage(key)} disabled={busy}><Icon type={icon}/>{name}</button>)}</nav>
      <div className="side-bottom"><span className={"dot " + (config ? "green" : "")}/>{config?.networkName || "Сервіс недоступний"}<a href="/docs" target="_blank" rel="noreferrer">Документація API ↗</a></div>
    </aside>
    <main>
      <header><span>{config ? config.networkName + " · Chain ID " + config.chainId : "Мережа не підключена"}</span>
        <button className="wallet" onClick={connect} disabled={busy}><Icon type="wallet"/>{wallet ? short(wallet.address) : "Підключити гаманець"}</button></header>
      <div className="content">
        {networkError && <Notice error>{networkError}</Notice>}
        {error && <Notice error>{error}</Notice>}
        {tx && <Notice error={tx.error}>{tx.text} <TxLink hash={tx.hash} config={config}/></Notice>}
        {page === "images" && <>
          <div className="heading"><h1>Перевірка зображень</h1><p>Збереження оригіналу в IPFS, реєстрація Merkle root і перевірка цілісності.</p></div>
          {!wallet && <div className="stage">Підключіть гаманець для запису в блокчейн.</div>}
          <div className="two">
            <Card title="Реєстрація оригіналу">
              <FilePicker file={original} setFile={setOriginal} disabled={busy}/>
              <div className="actions"><button className="primary" disabled={!wallet || !original || busy} onClick={() => run(registerImage)}>Зареєструвати</button></div>
              {registration && <><Hash label="CID" value={registration.cid}/><Hash label="Merkle root" value={registration.merkleRoot}/></>}
            </Card>
            <Card title="Перевірка цілісності">
              {cidForm(loadRecord, "Знайти")}
              <FilePicker file={candidate} setFile={setCandidate} disabled={busy}/>
              <div className="actions"><button className="primary" disabled={!wallet || !cid || !candidate || busy} onClick={() => run(verify)}>Перевірити в контракті</button></div>
              {verification && <Notice error={!verification.matches}>{verification.matches ? "Файл збігається з оригіналом" : "Виявлено зміну. Після підтвердження оракул обробить зображення."} Блок: {verification.blockIndex}</Notice>}
            </Card>
          </div>
          {record && <Card title="Запис у блокчейні">
            <Notice>{statuses[record.status]}</Notice><Hash label="CID" value={record.cid}/><Hash label="Merkle root" value={record.merkleRoot}/>
            <div className="actions"><button className="secondary" disabled={busy} onClick={() => run(loadRecord)}>Оновити статус</button>
              <button className="secondary" disabled={busy} onClick={() => run(async () => setIntegrity(await api("/integrity/" + encodeURIComponent(cid))))}>Перевірити дані IPFS</button>
              {record.status >= 3 && <button className="primary" onClick={() => {setPage("decision"); run(loadDecision);}}>Рішення моделі</button>}</div>
            {integrity && <Notice error={!integrity.valid}>{integrity.valid ? "Перевірені дані цілісні" : "Виявлено невідповідність"}<ul>{Object.entries(integrity.checks).map(([k,v]) => <li key={k}>{k}: {v ? "OK" : "Помилка"}</li>)}</ul></Notice>}
          </Card>}
        </>}
        {page === "models" && wallet?.admin && <>
          <div className="heading"><h1>Реєстрація моделей</h1><p>Хеші файлів моделей та їх спільна версія. Запис доступний лише адміністратору контракту.</p></div>
          <Card title="Поточні моделі">{models && Object.entries(models).map(([k,v]) => <div key={k}><Hash label={k} value={v}/><p className="small">{registered?.[k] ? "✓ Зареєстровано" : "Не зареєстровано"}</p></div>)}
            <div className="actions"><button className="primary" disabled={!models || busy || (registered && Object.values(registered).every(Boolean))} onClick={() => run(registerModels)}>Зареєструвати моделі</button><button className="secondary" disabled={busy} onClick={() => run(loadModels)}>Оновити</button></div>
          </Card>
        </>}
        {page === "decision" && <>
          <div className="heading"><h1>Рішення моделі</h1><p>Результат оракула, підтверджений транзакцією.</p></div>
          {cidForm(loadDecision, "Показати рішення")}
          {report ? <>
            <Card title={statuses[report.status]}>
              <div className="metrics"><div><small>Тип пошкодження</small><strong>{report.damageType}</strong></div><div><small>Упевненість RF</small><strong>{(report.confidence*100).toFixed(1)}%</strong></div><div><small>PSNR</small><strong>{report.psnrInfinite ? "∞" : report.psnr?.toFixed(2)}</strong></div><div><small>SSIM</small><strong>{report.ssim.toFixed(3)}</strong></div></div>
              {report.restorationMethod && <p>Метод відновлення: <strong>{report.restorationMethod}</strong></p>}
              <Hash label="Версія моделі" value={report.modelVersion}/><Hash label="Хеш вхідних даних" value={report.dataHash}/>
              <p>Транзакція рішення: <TxLink hash={report.resultTransaction} config={config}/></p>
              <div className="image-pair"><figure><img src={"/api/files/" + cid} alt="Оригінал"/><figcaption>Оригінал</figcaption></figure><figure><img src={"/api/files/" + report.restoredCID} alt="Результат"/><figcaption>{report.status === 4 ? "Результат з локального звіту (не прийнятий)" : "Відновлене"}</figcaption></figure></div>
            </Card>
            </> : <Card title="Рішення"><p className="muted">Введіть CID обробленого зображення.</p></Card>}
        </>}
        {page === "audit" && <>
          <div className="heading"><h1>Аудит рішень</h1><p>Історія RestorationCompleted / RestorationFailed безпосередньо з блокчейна.</p></div>
          <Card title="Історія"><button className="secondary" disabled={busy} onClick={() => run(loadAudit)}>Оновити</button>
            {audit && <div className="table-wrap"><table><thead><tr>{["Дата", "CID", "Результат", "PSNR / SSIM", "Версія моделі", "Транзакція"].map(x => <th key={x}>{x}</th>)}</tr></thead><tbody>
              {audit.records.map(r => <tr key={r.transactionHash}><td>{new Date(r.timestamp*1000).toLocaleString("uk-UA")}</td><td><button className="subtle" title={r.cid} onClick={() => {changeCid(r.cid); setPage("decision");}}>{short(r.cid)}</button></td><td>{statuses[r.status]}</td><td>{r.psnr} / {r.ssim}</td><td title={r.modelVersion}><code className="audit-version">{r.modelVersion}</code></td><td><TxLink hash={r.transactionHash} config={config} compact/></td></tr>)}
              </tbody></table>{!audit.records.length && <p className="muted">Поки немає рішень.</p>}</div>}
          </Card>
        </>}
      </div>
    </main>
  </div>;
}

createRoot(document.getElementById("root")).render(<App/>);
