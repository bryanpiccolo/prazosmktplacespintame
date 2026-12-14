"""Gera painel.html (autocontido, funciona offline) a partir do histórico."""
import datetime as dt
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
CHARTJS = BASE / "vendor" / "chart.umd.min.js"
CDN = '<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>'

SQL_PROMETIDO = """
WITH por_anuncio AS (      -- opção exibida ao comprador, por anúncio/CEP/dia
  SELECT data, marketplace, COALESCE(modalidade, CASE marketplace WHEN 'ml' THEN 'ML' WHEN 'site' THEN 'Site' ELSE 'Shopee' END) AS modalidade,
         anuncio_id, uf, regiao, MIN(dias_min) AS dmin, MIN(dias_max) AS dmax, MIN(frete) AS fr
  FROM consultas WHERE status = 'ok' AND data >= ?
  GROUP BY 1,2,3,4,5,6
)
SELECT data, CASE WHEN marketplace = 'shopee' THEN 'Shopee' WHEN marketplace = 'site' THEN modalidade WHEN modalidade = 'ML' THEN 'Mercado Livre'
            ELSE 'ML · ' || modalidade END AS canal,
       uf, regiao, ROUND(AVG(dmin), 2), ROUND(AVG(dmax), 2), ROUND(AVG(fr), 2)
FROM por_anuncio GROUP BY 1,2,3,4 ORDER BY 1
"""

SQL_SAUDE = """
SELECT marketplace, data, SUM(ok), COUNT(*) FROM (
  SELECT marketplace, data, anuncio_id, uf, regiao, MAX(status = 'ok') AS ok
  FROM consultas WHERE data = (SELECT MAX(data) FROM consultas c2 WHERE c2.marketplace = consultas.marketplace)
  GROUP BY 1,2,3,4,5
) GROUP BY 1,2
"""


def _r(v, c=2):
    return None if v is None else round(v, c)


def _ent(x, publico, minimo=3):
    """Resumo de entregas; no modo público não expõe quantidades de pedidos."""
    if not x["n"]:
        return None
    ok = x["nP"] >= minimo
    d = {"real": _r(x["real"]), "prom": _r(x["prom"]), "pct": _r(x["pct"], 4) if ok else None}
    if not publico:
        d.update(n=x["n"], nP=x["nP"], atrasos=x["atrasos"])
    return d


def _entregas(conn, hoje, publico):
    import metricas as M
    lim = hoje - dt.timedelta(days=30)
    ufs = [r[0] for r in conn.execute("SELECT DISTINCT uf FROM entregas WHERE data_entregue >= ?", (lim.isoformat(),))]
    out = {"tem": bool(ufs)}
    for reg in ("ambas", "capital", "interior"):
        rg = None if reg == "ambas" else reg
        sem = []
        seg = hoje - dt.timedelta(days=hoje.weekday())
        for i in range(16, -1, -1):
            a = seg - dt.timedelta(days=7 * i)
            x = M.entregas(conn, a, a + dt.timedelta(days=6), rg)
            if x["nP"]:
                sem.append([a.isoformat(), _r(x["pct"], 4)] + ([] if publico else [x["nP"]]))
        out[reg] = {"nac": _ent(M.entregas(conn, lim, hoje, rg), publico, 10),
                    "uf": {u: _ent(M.entregas(conn, lim, hoje, rg, u), publico) for u in ufs},
                    "sem": sem}
    return out


def _mensal(conn, hoje, publico):
    import metricas as M
    out = []
    for rot, r in M.mensal(conn, hoje):
        ent = _ent(r["ent"], publico, 10)
        out.append({"mes": rot, "prom": {c: _r(v) for c, v in r["prom"].items()},
                    "pmax": {c: _r(v) for c, v in r["prom_max"].items()}, "ent": ent})
    return out


def _dados(conn, dias, publico):
    hoje = dt.date.today()
    corte = (hoje - dt.timedelta(days=dias)).isoformat()
    return {
        "gerado": dt.datetime.now().strftime("%d/%m/%Y às %H:%M"),
        "publico": publico,
        "prom": conn.execute(SQL_PROMETIDO, (corte,)).fetchall(),
        # link público: só prazos — nenhum dado derivado de vendas
        "E": {"tem": False} if publico else _entregas(conn, hoje, publico),
        "mensal": [dict(m, ent=None) for m in _mensal(conn, hoje, publico)] if publico else _mensal(conn, hoje, publico),
        "saude": conn.execute(SQL_SAUDE).fetchall(),
    }


def gerar(conn, destino, dias=180, publico=False):
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    dados = json.dumps(_dados(conn, dias, publico), ensure_ascii=False, separators=(",", ":"))
    chart = f"<script>{CHARTJS.read_text(encoding='utf-8')}</script>" if CHARTJS.exists() else CDN
    html = HTML.replace("__CHARTJS__", chart).replace("__DADOS__", dados.replace("</", "<\\/"))
    destino.write_text(html, encoding="utf-8")
    return destino


HTML = r"""<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Prazos e Fretes</title>
<link rel="icon" type="image/png" href="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAFNUlEQVR4nOybXUwcVRSAzx0mhQLdBRoESVq2pSBUJbbdHX+iVjQpQRMbq9GYaA2J0fgkPw++YIJNX9vqg2+GGH1pKmlMA2r6gtXEpOzW/qFplVLaBlxsAnRhl/K313PGznZ2dxZmlt3pzgxfQrh/w7nn3HvuuXMvI4LDEcHhGDLAkcHBlwTGXsakhD9VHKCCARTBAwT7EMY+TGBynHN+lgtCf6fXO6D3ebZag+6BAdG1adP7jPNPMVsF1oCM8VkoHO7pbmpaWqlhSgN0cy64AoE3UfFDwFgtWBA0wl+CIHR9vGdPL2OMa7VJ6QIuv/8N/NWDym8Ei4JK16ERvv4iEJjH7CnNNlqFxwYHD3DGvsNKAWwADn0Up8PbHZJ0IrEuyQBHA4HHIRo9yyw88lrgTJhDZZ9pl6QL6vK4ESa/R+WP2015QtaJsW9lHVXEZVznzn2ADXeCfXmMdFQXxFzgy6Gh4oW5uRFMloONQVf4d9Hl2vFJff0M5WMzYCESoVXf1soTOMMf2hAKva7kYwbAlfIFcAqMPaUkRVWhBxwCDna9klZvhDzgEHDhq1TSolah3eFaBkDywSHgYLuV9Pp5ADicdQPoaVQoivDcli1Q7XbL6UwTWVqCG3fuwK+3bslpM9Glzd6tW+GRsjLIFmTUhs2bAY/b4MeRETATXQbwuN1gBmbJUaPLAPl5eWAGZslRs74IgsPJOQO0eb2rtjmD0eL8xARkAkseej6PIbmmpAQyQU67wOeBQFLZi9XV0FheDi3bt0Pv1asQDIdhLVhuBvx88yaMzcyAKAiwv7YW3Plre4eznAGinEPftWvyjnEjbqBeq6uDgjXsTi25Bsyh8v3Dw7IxSnAG0EzIY6tec2pi2ZufsdlZGEB3IB4uKoKWmhpIh5xeBPWERIUdGBX2YnSgEGkEW9z9KeyqqACjrO8EweHocoH55WUwA7PkqNFlgFE8rTEDs+So0eUCZzDcUMzVOhKL3L0L35w+DX+Ojsr5nR4PHNy3DwoLCkAv6iMxrZOnTMhIRWz3cMzv53ofequhQY69oUgEDnR1QXByMq6+EpU4efgwuAoLYRzj9YkrV8Ao2ZbR7vPJuhsOg6VodeoY8VVfX1LHCCqjOqKquNjwft0MGQqGDaA+troRDKZsp64rMHjUZYYMBcNhMJ2V2ugzZshQMDwDpnBBWub/LxfVlanvU5W6pWgUpufnIddkKKS1FR66fVv+3drSAhWlpUn1tEBRHXH5XttclEGkFQXI31obG2VfVULUH9evg4j5Onwhea+5WQ5R9Nrac+kSLOIIGSXbMpQokJYBiFocleZt2+STGS1oWv6EtzzD09OQLtmUoRhAvQiSE+mOJX9PTcE/GH/p2ow2SBvudXIBOzWKHaLX0vDiIqyFbMnAkY5tOUVVYRBNUg0GmEXh/Xg8RZThdKTdYrqLkZkyUM9Y/BQTCg0ZQM0k+mm2yZQMrjKA2rkugFPgPKbr/f8T5Px7cAg8L++4ko47Sj3q9/+OBbvAxuBAX+yQpCeUfFx8YYwdApvDBKE7Lp/YwM6zIHH0iaQdBvpHK31cADZD1kkQ3k0sTzJA5+7dF9EVDoKNoE9mcFa/0+H1Xk6s09xj4jaxFx/Yj8kIWBz5UxnGXm2XpJNa9SnfBtt8vlP4evEsfXoGFoX6zkXx6Xavtz9VmxVfhzt9vvOhcPhR/EMfYnYcrMM4Z+wj6ju59EoNDV2pHgkEmlg0+gpOqSchxz6dxUEawzj+m8D5D22S9Ive59O7U7YRjr8a+w8AAP//qVDZ6QAAAAZJREFUAwDVQjrP+oR6MwAAAABJRU5ErkJggg==">
<link rel="apple-touch-icon" href="data:image/png;base64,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">
__CHARTJS__
<style>
:root{color-scheme:light;--bg:#f4f3ef;--surface:#fcfcfb;--ink:#0b0b0b;--ink2:#52514e;--muted:#7a7974;--line:#e4e2dc;
--s1:#2a78d6;--s2:#eb6834;--s3:#1baf7a;--s4:#4a3aa7;--s5:#e87ba4;--s6:#008300;
--good:#0ca30c;--goodtxt:#006300;--crit:#d03b3b;--chip:#efede8;
--h0:#cde2fb;--h1:#9ec5f4;--h2:#6da7ec;--h3:#3987e5;--h4:#256abf;--h5:#184f95}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])){color-scheme:dark;--bg:#121211;--surface:#1a1a19;--ink:#fff;
--ink2:#c3c2b7;--muted:#8f8e86;--line:#2e2e2b;--s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#9085e9;--s5:#d55181;--s6:#008300;
--goodtxt:#3ecf3e;--chip:#262624}}
:root[data-theme="dark"]{color-scheme:dark;--bg:#121211;--surface:#1a1a19;--ink:#fff;--ink2:#c3c2b7;--muted:#8f8e86;--line:#2e2e2b;
--s1:#3987e5;--s2:#d95926;--s3:#199e70;--s4:#9085e9;--s5:#d55181;--s6:#008300;--goodtxt:#3ecf3e;--chip:#262624}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:1200px;margin:0 auto;padding:28px 16px 56px}
header{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;margin-bottom:18px}
h1{font-size:24px;margin:0;letter-spacing:-.015em}
.sub{color:var(--ink2);font-size:13px}
.filtros{display:flex;gap:8px;flex-wrap:wrap}
select{background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:7px 10px;font:inherit;max-width:100%}
.card{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:14px}
h2{font-size:15px;margin:0 0 4px;font-weight:650}
.h2sub{color:var(--ink2);font-size:12.5px;margin:0 0 14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px;margin-bottom:14px}
.kpi{margin:0}
.kpi .rot{color:var(--ink2);font-size:12.5px;display:flex;align-items:center;gap:6px}
.kpi .val{font-size:30px;font-weight:680;letter-spacing:-.02em;margin-top:4px}
.kpi .val small{font-size:14px;font-weight:450;color:var(--ink2);margin-left:3px}
.kpi .det{font-size:12.5px;color:var(--ink2)}
.dot{width:10px;height:10px;border-radius:3px;display:inline-block;flex:none;margin-right:6px;vertical-align:-1px}
.piora{color:var(--crit);font-weight:600}.melhora{color:var(--goodtxt);font-weight:600}
.insights{list-style:none;margin:0;padding:0;display:grid;gap:10px}
.insights li{display:flex;gap:10px;align-items:flex-start;line-height:1.45}
.insights .ic{flex:none;width:22px;height:22px;border-radius:6px;display:grid;place-items:center;font-size:12px;font-weight:700;background:var(--chip);color:var(--ink2)}
.insights .ic.alerta{background:color-mix(in srgb,var(--crit) 16%,transparent);color:var(--crit)}
.insights .ic.bom{background:color-mix(in srgb,var(--good) 16%,transparent);color:var(--goodtxt)}
.grid2{display:grid;grid-template-columns:1fr;gap:14px}
@media(min-width:960px){.grid2{grid-template-columns:3fr 2fr}}
.grid2 .card{margin-bottom:0}
.graf{position:relative;height:280px}
.tabela{overflow-x:auto;margin:0 -4px}
table{border-collapse:separate;border-spacing:0;width:100%;font-size:13px}
th,td{padding:5px 8px;text-align:right;white-space:nowrap}
td{border-top:1px solid var(--line)}
th{color:var(--ink2);font-weight:550;font-size:12px;cursor:pointer;user-select:none;vertical-align:bottom}
th:hover{color:var(--ink)}
th:first-child,td:first-child{text-align:left}
th .dot{margin-right:5px;vertical-align:-1px}
.cel{display:inline-block;min-width:44px;text-align:center;border-radius:6px;padding:2px 6px;font-variant-numeric:tabular-nums;font-weight:550}
.d{font-size:11px;margin-left:4px;display:inline-block;min-width:34px;text-align:left}
.leg{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--ink2);margin-top:10px;flex-wrap:wrap}
.leg .sw{width:18px;height:10px;border-radius:2px}
.vazio{color:var(--ink2);padding:24px;text-align:center}
.rodape{color:var(--muted);font-size:12px;margin-top:18px;line-height:1.6}
.sep{border-left:1px solid var(--line)}
tr.reg td{padding:14px 8px 6px;font-size:11.5px;font-weight:650;letter-spacing:.04em;text-transform:uppercase;color:var(--ink2);border-top:none;text-align:left}
</style>
</head>
<body>
<main>
<header>
  <div>
    <h1 id="titulo">Prazos de entrega</h1>
    <div class="sub"><span id="mkts">Mercado Livre</span> · 27 estados · atualizado em <span id="gerado"></span></div>
  </div>
  <div class="filtros">
    <select id="f-ind" aria-label="Indicador"><option value="prazo">Ver prazo (dias)</option><option value="frete">Ver frete (R$)</option></select>
    <select id="f-reg" aria-label="Região"><option value="ambas">Capital e interior (média)</option><option value="capital">Só capitais</option><option value="interior">Só interior</option></select>
    <select id="f-met" aria-label="Prazo"><option value="min">Prazo prometido (1ª data)</option><option value="max">Prazo prometido (última data)</option></select>
    <select id="f-dias" aria-label="Período do gráfico"><option value="30">Gráfico: 30 dias</option><option value="90" selected>Gráfico: 90 dias</option><option value="100000">Gráfico: tudo</option></select>
  </div>
</header>

<section class="kpis" id="kpis"></section>

<section class="card">
  <h2>Pontos de atenção</h2>
  <p class="h2sub">Gerado automaticamente a partir da última coleta, comparando com 7 dias antes.</p>
  <ul class="insights" id="insights"></ul>
</section>

<section class="card">
  <h2 id="t-uf-tit">Prazo por estado</h2>
  <p class="h2sub" id="t-uf-sub">Dias corridos entre a compra e a entrega prometida. Quanto mais escuro, mais demorado. ▲/▼ = variação em 7 dias. Estados agrupados por região, na ordem de importância de vendas do e-commerce. Clique no título de uma coluna para ordenar.</p>
  <div class="tabela" id="t-uf"></div>
  <div class="leg" id="leg-heat"></div>
</section>

<section class="grid2">
  <div class="card">
    <h2 id="g-tit">Evolução do prazo prometido</h2>
    <p class="h2sub" id="g-sub">Média dos 27 estados, em dias.</p>
    <div class="graf"><canvas id="g-linha" aria-label="Evolução do prazo prometido por canal"></canvas></div>
  </div>
  <div class="card" id="card-entregas">
    <h2>Entregas no prazo — Mercado Livre</h2>
    <p class="h2sub">Pedidos reais entregues até a data prometida, por semana.</p>
    <div class="graf"><canvas id="g-entregas" aria-label="Percentual de entregas no prazo por semana"></canvas></div>
  </div>
</section>

<section class="card" style="margin-top:14px">
  <h2>Resumo mensal</h2>
  <p class="h2sub" id="mes-sub">Prazo prometido médio (dias, média dos 27 estados, capital e interior).</p>
  <div class="tabela" id="t-mes"></div>
</section>

<div class="rodape" id="rodape"></div>
</main>

<script>
const D = __DADOS__;
const $ = id => document.getElementById(id);
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
const num = (v, c=1) => v==null||isNaN(v) ? "–" : v.toFixed(c).replace(".", ",");
const fmt = d => d.slice(8,10)+"/"+d.slice(5,7);
const menos = (d,n) => { const x=new Date(d+"T12:00:00"); x.setDate(x.getDate()-n); return x.toISOString().slice(0,10); };
const media = a => { const v=a.filter(x=>x!=null&&!isNaN(x)); return v.length ? v.reduce((s,x)=>s+x,0)/v.length : null; };
const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
$("gerado").textContent = D.gerado;

// ---------- canais (cor fixa por canal, nunca por posição)
const ORDEM_ML = ["Full","Coleta","Agência","Correios","Flex","Frete próprio","ML"];
const SLOTS_ML = ["--s1","--s3","--s6"];
const canais = [...new Set(D.prom.map(r=>r[1]))].sort((a,b) => {
  const k = c => c==="Shopee" ? 99 : c==="Site" ? 90 : c.startsWith("Site") ? 91 : c==="Mercado Livre" ? 0 : (ORDEM_ML.indexOf(c.replace("ML · ",""))+1 || 50);
  return k(a)-k(b) || a.localeCompare(b);
});
const COR = {}; let iml = 0;
const ehSite = c => c.startsWith("Site");
canais.forEach(c => COR[c] = c==="Shopee" ? "--s2" : c==="Site" ? "--s4" : ehSite(c) ? "--s5" : SLOTS_ML[Math.min(iml++, SLOTS_ML.length-1)]);
const canaisML = canais.filter(c => c!=="Shopee" && !ehSite(c));  // inclui "Mercado Livre" (modo sem login)
const canaisSite = canais.filter(ehSite);
$("mkts").textContent = [canaisML.length&&"Mercado Livre", canais.includes("Shopee")&&"Shopee", canaisSite.length&&"site"].filter(Boolean).join(", ").replace(/, ([^,]*)$/, " e $1");
// Ordem por importância de vendas no e-commerce: regiões (Sudeste, Sul, Centro-Oeste,
// Nordeste, Norte) e, dentro delas, estados do maior para o menor peso nas compras online.
const REGIOES = [["Sudeste",["SP","MG","RJ","ES"]], ["Sul",["PR","RS","SC"]],
  ["Centro-Oeste",["DF","GO","MT","MS"]], ["Nordeste",["BA","PE","CE","RN","PB","AL","MA","PI","SE"]],
  ["Norte",["PA","AM","TO","RO","AC","AP","RR"]]];
const POS = {}, REG = {}; let _p = 0;
REGIOES.forEach(([r, us]) => us.forEach(u => { POS[u] = _p++; REG[u] = r; }));
const UFS = [...new Set(D.prom.map(r=>r[2]))].sort((a,b) => (POS[a]??99) - (POS[b]??99) || a.localeCompare(b));

// ---------- índice: data|canal|uf|regiao -> [dmin,dmax]
const IDX = {}, DATAS = {};
D.prom.forEach(([d,c,u,r,a,b,f]) => { IDX[d+"|"+c+"|"+u+"|"+r] = [a,b,f]; (DATAS[c] = DATAS[c]||new Set()).add(d); });
Object.keys(DATAS).forEach(c => DATAS[c] = [...DATAS[c]].sort());
const ultima = c => DATAS[c] ? DATAS[c][DATAS[c].length-1] : null;
const dataRef = (c, alvo, folga=3) => { // data coletada mais próxima <= alvo (até `folga` dias antes)
  const ds = (DATAS[c]||[]).filter(d => d<=alvo && d>=menos(alvo,folga)); return ds.length ? ds[ds.length-1] : null; };

function val(F, c, uf, d){
  if (!d) return null;
  const i = F.ind==="frete" ? 2 : F.met==="min" ? 0 : 1;
  const regs = F.reg==="ambas" ? ["capital","interior"] : [F.reg];
  const ufs = uf ? [uf] : UFS;
  const porUF = ufs.map(u => media(regs.map(r => (IDX[d+"|"+c+"|"+u+"|"+r]||[])[i])));
  return media(porUF);
}
const agora = (F,c,uf) => val(F,c,uf,ultima(c));
const antes = (F,c,uf) => { const u=ultima(c); return u ? val(F,c,uf,dataRef(c,menos(u,7))) : null; };
const delta = (F,c,uf) => { const a=agora(F,c,uf), b=antes(F,c,uf); return a==null||b==null ? null : a-b; };

// ---------- entregas reais (últimos 30 dias)
// pré-calculadas no Python; no link público não há quantidade de pedidos
const PUB = !!D.publico, TEM_ENT = !!(D.E && D.E.tem);
const VAZIO = {real:null, prom:null, pct:null};
function entregas(F, uf){
  const g = (D.E||{})[F.reg]; if (!g) return VAZIO;
  return (uf ? g.uf[uf] : g.nac) || VAZIO;
}

const seta = (dif, casas=1) => dif==null||Math.abs(dif)<0.05 ? "" :
  `<span class="${dif>0?"piora":"melhora"}">${dif>0?"▲ +":"▼ −"}${num(Math.abs(dif),casas)}</span>`;
const FR = F => F.ind === "frete";
const vfmt = (F, v) => v==null||isNaN(v) ? "–" : FR(F) ? (v < 0.005 ? "grátis" : "R$ " + num(v,2)) : num(v);
const unid = F => FR(F) ? "reais" : "dias";
const setaI = (F, dif) => FR(F) ? (dif==null||Math.abs(dif)<0.5 ? "" : seta(dif, 2)) : seta(dif);
const nomeCanal = c => `<span class="dot" style="background:${css(COR[c])}"></span>${esc(c)}`;

// ---------- render
let gL, gE, ordem = {col: 0, asc: true};
const F = () => ({ind: $("f-ind").value, reg: $("f-reg").value, met: $("f-met").value, dias: +$("f-dias").value});

function kpis(F){
  const h = canais.map(c => {
    const v = agora(F,c), d = delta(F,c);
    const vv = FR(F) ? `<small style="margin:0 4px 0 0">R$</small>${num(v,2)}` : `${num(v)}<small>dias</small>`;
    return `<div class="card kpi"><div class="rot">${nomeCanal(c)}</div>
      <div class="val">${vv}</div>
      <div class="det">${d==null ? (FR(F) ? "frete médio pago pelo comprador" : "prazo médio prometido") : `${setaI(F,d)||"estável"} vs 7 dias antes`}</div></div>`;
  });
  const e = entregas(F);
  if (TEM_ENT && !FR(F)){
    h.push(`<div class="card kpi"><div class="rot">Entregas ML no prazo · 30 dias</div>
      <div class="val">${e.pct==null?"–":Math.round(e.pct*100)+"%"}</div>
      <div class="det">${PUB || e.nP==null ? "pedidos reais entregues" : `${e.atrasos} atrasos em ${e.nP} pedidos`}</div></div>`);
    h.push(`<div class="card kpi"><div class="rot">Prazo real ML · 30 dias</div>
      <div class="val">${num(e.real)}<small>dias</small></div>
      <div class="det">prometido: ${num(e.prom)} dias</div></div>`);
  }
  $("kpis").innerHTML = h.join("") || `<div class="card vazio">Ainda não há coletas.</div>`;
}

function insightsFrete(F){
  const L = [], add = (tipo, txt) => L.push(`<li><span class="ic ${tipo}">${tipo==="alerta"?"!":tipo==="bom"?"✓":"i"}</span><span>${txt}</span></li>`);
  const rs = v => "R$ " + num(v,2);
  // 1. tendência por canal
  canais.forEach(c => { const d = delta(F,c);
    if (d!=null && Math.abs(d)>=1) add(d>0?"alerta":"bom", `<b>${esc(c)}</b>: o frete médio ${d>0?"subiu":"caiu"} <b>${rs(Math.abs(d))}</b> na última semana (agora ${rs(agora(F,c))}).`); });
  // 2. estados que encareceram
  const altas = [];
  canais.forEach(c => UFS.forEach(u => { const d = delta(F,c,u); if (d!=null && d>=3) altas.push([d,u,c]); }));
  altas.sort((a,b)=>b[0]-a[0]);
  if (altas.length) add("alerta", `Frete subiu R$ 3 ou mais em 7 dias: ${altas.slice(0,6).map(([d,u,c])=>`<b>${u}</b> (${esc(c)} +${rs(d)})`).join(", ")}${altas.length>6?` e mais ${altas.length-6}`:""}.`);
  // 3. frete grátis no ML
  canaisML.forEach(c => { const tot = UFS.filter(u=>agora(F,c,u)!=null), gr = tot.filter(u=>agora(F,c,u)<0.005), pago = tot.filter(u=>agora(F,c,u)>=0.005);
    if (tot.length) add(gr.length===tot.length?"bom":"", `<b>${esc(c)}</b>: frete grátis para o comprador em <b>${gr.length} de ${tot.length}</b> estados${pago.length?`; paga frete em ${pago.sort((a,b)=>agora(F,c,b)-agora(F,c,a)).slice(0,6).map(u=>`<b>${u}</b> ${rs(agora(F,c,u))}`).join(", ")}${pago.length>6?` e mais ${pago.length-6}`:""}`:""}.`); });
  // 4. ML x site
  if (canaisML.length && canaisSite.length){
    const dif = UFS.map(u => { const m = Math.min(...canaisML.map(c=>agora(F,c,u)??Infinity)), s = agora(F,"Site",u); return isFinite(m)&&s!=null ? [s-m,u] : null; }).filter(Boolean);
    const g = media(dif.map(x=>x[0]));
    const caros = dif.filter(x=>x[0]>=10).sort((a,b)=>b[0]-a[0]);
    if (g!=null) add(g>=10?"alerta":"", `O frete mais barato do <b>site</b> custa em média <b>${rs(Math.abs(g))} ${g>=0?"a mais":"a menos"}</b> que o do <b>Mercado Livre</b>${caros.length?`; diferença de R$ 10 ou mais em <b>${caros.length} estado${caros.length>1?"s":""}</b> (${caros.slice(0,5).map(([d,u])=>`${u} +${rs(d)}`).join(", ")})`:""}. Frete é um dos principais motivos de abandono de carrinho: onde a diferença é grande, o cliente tende a comprar no ML.`);
    const exp = canaisSite.find(c=>c!=="Site");
    if (exp){ const e = media(UFS.map(u => { const a=agora(F,"Site",u), b=agora(F,exp,u); return a==null||b==null?null:b-a; }));
      const pz = media(UFS.map(u => { const a=agora({...F,ind:"prazo"},"Site",u), b=agora({...F,ind:"prazo"},exp,u); return a==null||b==null?null:a-b; }));
      if (e!=null && e>=0.5) add("", `No site, o frete expresso custa em média <b>${rs(e)}</b> a mais que o mais barato${pz!=null&&pz>=0.5?`, para chegar <b>${num(pz)} dias</b> antes`:""}.`); }
  }
  // 5. estados mais caros mesmo no canal mais barato
  const caros = UFS.map(u => [Math.min(...canais.map(c=>agora(F,c,u)??Infinity)), u]).filter(x=>isFinite(x[0])).sort((a,b)=>b[0]-a[0]);
  if (caros.length && caros[0][0]>=15) add("", `Frete mais caro mesmo no canal mais barato: ${caros.filter(x=>x[0]>=15).slice(0,5).map(([v,u])=>`<b>${u}</b> ${rs(v)}`).join(", ")}.`);
  $("insights").innerHTML = L.join("") || `<li class="vazio">Sem variações relevantes de frete.</li>`;
}

function insights(F){
  if (FR(F)) return insightsFrete(F);
  const L = [], add = (tipo, txt) => L.push(`<li><span class="ic ${tipo}">${tipo==="alerta"?"!":tipo==="bom"?"✓":"i"}</span><span>${txt}</span></li>`);
  // 1. tendência nacional por canal
  canais.forEach(c => { const d = delta(F,c);
    if (d!=null && Math.abs(d)>=0.3) add(d>0?"alerta":"bom", `<b>${esc(c)}</b>: o prazo médio ${d>0?"piorou":"melhorou"} <b>${num(Math.abs(d))} dia${Math.abs(d)>=1.95?"s":""}</b> na última semana (agora ${num(agora(F,c))} dias).`); });
  // 2. estados que pioraram
  const pioras = [];
  canais.forEach(c => UFS.forEach(u => { const d = delta(F,c,u); if (d!=null && d>=1) pioras.push([d,u,c]); }));
  pioras.sort((a,b)=>b[0]-a[0]);
  if (pioras.length) add("alerta", `Prazo aumentou 1 dia ou mais em 7 dias: ${pioras.slice(0,6).map(([d,u,c])=>`<b>${u}</b> (${esc(c)} +${num(d)})`).join(", ")}${pioras.length>6?` e mais ${pioras.length-6}`:""}.`);
  // 3. ML x Shopee
  if (canaisML.length && canais.includes("Shopee")){
    let ml=[], sh=[];
    UFS.forEach(u => { const m = Math.min(...canaisML.map(c=>agora(F,c,u)??Infinity)), s = agora(F,"Shopee",u);
      if (isFinite(m) && s!=null){ if (s-m>=1) ml.push([s-m,u]); else if (m-s>=1) sh.push([m-s,u]); } });
    ml.sort((a,b)=>b[0]-a[0]); sh.sort((a,b)=>b[0]-a[0]);
    const t = [];
    if (ml.length) t.push(`o <b>Mercado Livre</b> entrega pelo menos 1 dia mais rápido em <b>${ml.length} estado${ml.length>1?"s":""}</b> (maior diferença: ${ml[0][1]}, ${num(ml[0][0])} dias)`);
    if (sh.length) t.push(`a <b>Shopee</b> é mais rápida em <b>${sh.length}</b> (${sh.slice(0,4).map(x=>x[1]).join(", ")})`);
    if (t.length) add("", (t.join("; ")).replace(/^o /,"O ") + ". Onde um canal é bem mais lento, vale reforçar o outro nos anúncios e campanhas.");
    else add("", "Mercado Livre e Shopee prometem prazos parecidos (menos de 1 dia de diferença) em todos os estados.");
  }
  // 3b. ML x site
  if (canaisML.length && canaisSite.length){
    const cmp = (cs) => { let a=[], b=[];
      UFS.forEach(u => { const m = Math.min(...canaisML.map(c=>agora(F,c,u)??Infinity)), s = agora(F,cs,u);
        if (isFinite(m) && s!=null){ if (s-m>=1) a.push([s-m,u]); else if (m-s>=1) b.push([m-s,u]); } });
      a.sort((x,y)=>y[0]-x[0]); b.sort((x,y)=>y[0]-x[0]); return [a,b]; };
    const [mlMelhor, siteMelhor] = cmp("Site");
    const t = [];
    if (mlMelhor.length) t.push(`o <b>Mercado Livre</b> promete pelo menos 1 dia a menos que o frete mais barato do site em <b>${mlMelhor.length} estado${mlMelhor.length>1?"s":""}</b> (maior diferença: ${mlMelhor[0][1]}, ${num(mlMelhor[0][0])} dias)`);
    if (siteMelhor.length) t.push(`o <b>site</b> é mais rápido em <b>${siteMelhor.length}</b> (${siteMelhor.slice(0,4).map(x=>x[1]).join(", ")})`);
    const exp = canaisSite.find(c=>c!=="Site");
    let e = "";
    if (exp){ const g = media(UFS.map(u => { const a=agora(F,"Site",u), b=agora(F,exp,u); return a==null||b==null?null:a-b; }));
      if (g!=null && g>=0.5) e = ` No site, o frete expresso encurta em média <b>${num(g)} dias</b> em relação ao mais barato.`; }
    if (t.length) add("", (t.join("; ")).replace(/^o /,"O ") + "." + e);
    else add("", "Mercado Livre e o frete mais barato do site prometem prazos parecidos (menos de 1 dia de diferença) em todos os estados." + e);
  }
  // 4. Full x demais modalidades
  const full = canaisML.find(c=>c.endsWith("Full")), outra = canaisML.find(c=>!c.endsWith("Full"));
  if (full && outra){
    const g = media(UFS.map(u => { const a=agora(F,outra,u), b=agora(F,full,u); return a==null||b==null?null:a-b; }));
    let top = null; UFS.forEach(u => { const a=agora(F,outra,u), b=agora(F,full,u); if(a!=null&&b!=null&&(!top||a-b>top[0])) top=[a-b,u]; });
    if (g!=null) add(g>0?"bom":"", `<b>Full</b> entrega em média <b>${num(Math.abs(g))} dia${Math.abs(g)>=1.95?"s":""} ${g>0?"mais rápido":"mais devagar"}</b> que ${esc(outra.replace("ML · ",""))}${top&&top[0]>=1?` — maior ganho em ${top[1]} (${num(top[0])} dias)`:""}. Use isso para decidir quais produtos levar ao Full.`);
  }
  // 5. estados mais lentos, mesmo no melhor canal
  const lentos = UFS.map(u => [Math.min(...canais.map(c=>agora(F,c,u)??Infinity)), u]).filter(x=>isFinite(x[0])).sort((a,b)=>b[0]-a[0]);
  if (lentos.length && lentos[0][0]>=7) add("", `Prazos mais longos mesmo no canal mais rápido: ${lentos.filter(x=>x[0]>=7).slice(0,5).map(([v,u])=>`<b>${u}</b> ${num(v)} dias`).join(", ")}.`);
  // 6. entregas reais
  const e = entregas(F);
  if (e.pct != null){
    const porUF = UFS.map(u => [u, entregas(F,u)]).filter(([,x]) => x.pct!=null && x.pct<1).sort((a,b)=>a[1].pct-b[1].pct);
    const dif = e.real!=null&&e.prom!=null ? e.real-e.prom : null;
    add(e.pct<0.9?"alerta":"bom", `<b>${Math.round(e.pct*100)}%</b> das entregas do ML nos últimos 30 dias chegaram até a data prometida${dif!=null?`; na média, chegaram <b>${num(Math.abs(dif))} dia${Math.abs(dif)>=1.95?"s":""} ${dif<=0?"antes":"depois"}</b> do prometido`:""}.${porUF.length?` Mais atrasos: ${porUF.slice(0,4).map(([u,x])=>`<b>${u}</b> (${PUB||x.nP==null ? Math.round(x.pct*100)+"% no prazo" : `${x.atrasos} de ${x.nP}`})`).join(", ")}.`:""}`);
  } else if (!TEM_ENT && !PUB) add("", "Os pedidos reais do Mercado Livre (prometido × entregue) aparecem aqui assim que as primeiras entregas forem registradas.");
  $("insights").innerHTML = L.join("") || `<li class="vazio">Sem variações relevantes. Com mais dias de coleta, este quadro fica mais rico.</li>`;
}

function tabela(F){
  const RAMP = ["--h0","--h1","--h2","--h3","--h4","--h5"];
  const todos = []; canais.forEach(c => UFS.forEach(u => { const v=agora(F,c,u); if(v!=null) todos.push(v); }));
  const mn = Math.min(...todos), mx = Math.max(...todos);
  const bin = v => Math.max(0, Math.min(5, Math.floor((v-mn)/Math.max(0.01,mx-mn)*6)));
  const temEnt = TEM_ENT && !FR(F);
  const linhas = UFS.map(u => {
    const vs = canais.map(c => agora(F,c,u));
    const ord = canais.map((c,i)=>[vs[i],c]).filter(x=>x[0]!=null).sort((a,b)=>a[0]-b[0]);
    const e = entregas(F,u);
    return {u, vs, ds: canais.map(c=>delta(F,c,u)), melhor: ord[0], margem: ord.length>1 ? ord[1][0]-ord[0][0] : null, e};
  });
  const chave = [r=>POS[r.u]??99, ...canais.map((c,i)=>r=>r.vs[i]??-1), r=>r.melhor?r.melhor[0]:99, r=>r.e.real??-1, r=>r.e.pct??2];
  linhas.sort((a,b) => { const k=chave[ordem.col]||chave[0], x=k(a), y=k(b); return (x<y?-1:x>y?1:0)*(ordem.asc?1:-1); });
  const comp = canais.length > 1;   // "Mais rápido" só faz sentido com mais de um canal
  const cab = ["Estado (por região)", ...canais.map(nomeCanal), ...(comp?[FR(F)?"Mais barato":"Mais rápido"]:[]), ...(temEnt?["Real ML*","No prazo*"]:[])];
  let h = `<table><thead><tr>${cab.map((t,i)=>`<th data-col="${i}" class="${i===canais.length+1?"sep":""}">${t}${ordem.col===i?(ordem.asc?" ↑":" ↓"):""}</th>`).join("")}</tr></thead><tbody>`;
  const agrupar = ordem.col === 0 && ordem.asc;
  let regAtual = null;
  linhas.forEach(r => {
    if (agrupar && REG[r.u] !== regAtual){
      regAtual = REG[r.u];
      h += `<tr class="reg"><td colspan="${cab.length}">${esc(regAtual || "Outros")}</td></tr>`;
    }
    h += `<tr><td><b>${r.u}</b></td>` + r.vs.map((v,i) => { if (v==null) return "<td>–</td>";
      const b = bin(v); return `<td><span class="cel" style="background:var(${RAMP[b]});color:${b>=3?"#fff":"#0b0b0b"}">${vfmt(F,v)}</span><span class="d">${setaI(F,r.ds[i])}</span></td>`; }).join("");
    if (comp) h += `<td class="sep">${r.melhor ? (r.margem!=null&&r.margem<0.5 ? `<span style="color:var(--ink2)">empate</span>` : `${nomeCanal(r.melhor[1])}${r.margem!=null?` <span style="color:var(--ink2)">(${FR(F)?"R$ "+num(r.margem,2)+" mais barato":num(r.margem)+" d à frente"})</span>`:""}`) : "–"}</td>`;
    if (temEnt) h += `<td>${r.e.real!=null?num(r.e.real):"–"}</td><td>${r.e.pct!=null?`<span class="${r.e.pct<0.85?"piora":""}">${r.e.pct<0.85?"⚠ ":""}${Math.round(r.e.pct*100)}%</span>${PUB||r.e.nP==null?"":` <span style="color:var(--muted)">(${r.e.nP})</span>`}`:"–"}</td>`;
    h += "</tr>";
  });
  $("t-uf").innerHTML = h + "</tbody></table>";
  document.querySelectorAll("#t-uf th").forEach(th => th.onclick = () => {
    const c = +th.dataset.col; ordem = {col:c, asc: ordem.col===c ? !ordem.asc : c===0}; tabela(F); });
  const passo = (mx-mn)/6;
  const fr = FR(F), fx = v => fr ? "R$ "+num(v,2) : num(v)+" dias";
  $("leg-heat").innerHTML = todos.length ? `<span>${fr?"Mais barato":"Mais rápido"}</span>` + RAMP.map((v,i)=>`<span class="sw" style="background:var(${v})" title="${fx(mn+passo*i)} a ${fx(mn+passo*(i+1))}"></span>`).join("") +
    `<span>${fr?"Mais caro":"Mais lento"}</span><span style="margin-left:10px">(${fx(mn)} a ${fx(mx)})</span>` + (temEnt?`<span style="margin-left:auto">* pedidos reais entregues nos últimos 30 dias${PUB?"":" (entre parênteses, nº de pedidos)"}</span>`:"") : "";
}

function graficos(F){
  const eixo = {ticks:{color:css("--ink2")}, grid:{color:css("--line")}, border:{display:false}};
  const lim = menos(new Date().toISOString().slice(0,10), F.dias);
  const datas = [...new Set(canais.flatMap(c => (DATAS[c]||[]).filter(d=>d>=lim)))].sort();
  gL && gL.destroy();
  gL = new Chart($("g-linha"), {type:"line",
    data:{labels: datas.map(fmt), datasets: canais.map(c => ({label:c, data: datas.map(d => (DATAS[c]||[]).includes(d) ? val(F,c,null,d) : null),
      borderColor: css(COR[c]), backgroundColor: css(COR[c]), borderWidth:2, tension:.25, spanGaps:true,
      pointRadius: datas.length>30?0:3, pointHoverRadius:5}))},
    options:{responsive:true, maintainAspectRatio:false, interaction:{mode:"index",intersect:false},
      scales:{y:{...eixo, beginAtZero:true, title:{display:true,text:FR(F)?"R$":"dias",color:css("--ink2")}}, x:{...eixo, grid:{display:false}, ticks:{color:css("--ink2"),maxRotation:0,autoSkipPadding:12}}},
      plugins:{legend:{labels:{color:css("--ink"),boxWidth:12,boxHeight:12}}, tooltip:{callbacks:{label:x=>` ${x.dataset.label}: ${FR(F)?"R$ "+num(x.parsed.y,2):num(x.parsed.y)+" dias"}`}}}}});

  // entregas por semana (segunda-feira)
  if (!$("g-entregas")) return;
  const sem = ((D.E||{})[F.reg]||{}).sem || [];
  gE && gE.destroy();
  if (!sem.length){ $("g-entregas").parentElement.innerHTML = `<div class="vazio">Ainda sem entregas registradas.</div>`; return; }
  gE = new Chart($("g-entregas"), {type:"line",
    data:{labels: sem.map(k=>"sem. "+fmt(k[0])), datasets:[{label:"% no prazo", data: sem.map(k=>k[1]*100),
      borderColor: css("--s1"), backgroundColor: css("--s1"), borderWidth:2, tension:.25, pointRadius:3}]},
    options:{responsive:true, maintainAspectRatio:false,
      scales:{y:{...eixo, min:0, max:100, ticks:{color:css("--ink2"), callback:v=>v+"%"}}, x:{...eixo, grid:{display:false}, ticks:{color:css("--ink2"),maxRotation:0,autoSkipPadding:12}}},
      plugins:{legend:{display:false}, tooltip:{callbacks:{label:x=>` ${Math.round(x.parsed.y)}% no prazo${sem[x.dataIndex][2]?` (${sem[x.dataIndex][2]} pedidos)`:""}`}}}}});
}

function rodape(){
  const nome = {ml:"Mercado Livre", shopee:"Shopee", site:"Site"};
  $("rodape").innerHTML = "Última coleta: " + (D.saude.map(([m,d,ok,t]) => `${nome[m]||m} em ${fmt(d)} — ${ok} de ${t} consultas com prazo`).join(" · ") || "nenhuma") +
    "<br>Cada canal é medido em anúncios representativos (os mais vendidos de cada modalidade de envio), simulando entrega para uma capital e uma cidade do interior de cada estado. " +
    "O prazo e o frete considerados são os da opção de frete que o marketplace exibe ao comprador (no Mercado Livre, o valor que o comprador paga; 0 = frete grátis). No site, \"Site\" é a opção de frete mais barata do carrinho e \"Site · expresso\" a mais rápida, com saída de Florianópolis; prazos em dias úteis foram convertidos para dias corridos.";
}

const MESES = ["jan","fev","mar","abr","mai","jun","jul","ago","set","out","nov","dez"];
function mensalFrete(f){
  const todas = [...new Set(canais.flatMap(c => DATAS[c]||[]))].sort();
  if (!todas.length){ $("t-mes").innerHTML = `<div class="vazio">Ainda não há coletas.</div>`; return; }
  const ult = todas[todas.length-1], porMes = {};
  todas.forEach(d => (porMes[d.slice(0,7)] = porMes[d.slice(0,7)]||[]).push(d));
  const meses = Object.keys(porMes).sort().reverse();
  const linha = m => canais.map(c => media(porMes[m].filter(d=>(DATAS[c]||[]).includes(d)).map(d=>val(f,c,null,d))));
  const rot = m => MESES[+m.slice(5,7)-1]+"/"+m.slice(2,4) + (m===ult.slice(0,7) ? ` (até ${fmt(ult)})` : "");
  let h = `<table><thead><tr><th>Mês</th>${canais.map(c=>`<th>${nomeCanal(c)}</th>`).join("")}</tr></thead><tbody>`;
  meses.forEach(m => { h += `<tr><td>${rot(m)}</td>${linha(m).map(v=>`<td>${vfmt(f,v)}</td>`).join("")}</tr>`; });
  const fech = meses.filter(m => m!==ult.slice(0,7));
  if (fech.length > 1) h += `<tr><td><b>Média dos meses fechados</b></td>${canais.map((c,i)=>`<td><b>${vfmt(f,media(fech.map(m=>linha(m)[i])))}</b></td>`).join("")}</tr>`;
  $("t-mes").innerHTML = h + "</tbody></table>";
}

function textos(f){
  const fr = FR(f);
  $("titulo").textContent = fr ? "Frete para o comprador" : "Prazos de entrega";
  $("f-met").disabled = fr;
  $("t-uf-tit").textContent = fr ? "Frete por estado" : "Prazo por estado";
  $("t-uf-sub").textContent = fr
    ? "Valor do frete que o comprador paga, em reais (grátis = frete grátis para o cliente). Quanto mais escuro, mais caro. ▲/▼ = variação em 7 dias. Estados agrupados por região, na ordem de importância de vendas do e-commerce. Clique no título de uma coluna para ordenar."
    : "Dias corridos entre a compra e a entrega prometida. Quanto mais escuro, mais demorado. ▲/▼ = variação em 7 dias. Estados agrupados por região, na ordem de importância de vendas do e-commerce. Clique no título de uma coluna para ordenar.";
  $("g-tit").textContent = fr ? "Evolução do frete" : "Evolução do prazo prometido";
  $("g-sub").textContent = fr ? "Média dos 27 estados, em reais." : "Média dos 27 estados, em dias.";
  $("mes-sub").textContent = fr ? "Frete médio pago pelo comprador (R$, média dos 27 estados, calculado das coletas diárias)." : "Prazo prometido médio (dias, média dos 27 estados, capital e interior).";
}

function mensal(){
  const f = F();
  if (FR(f)) return mensalFrete(f);
  const M = D.mensal || [];
  if (!M.length){ $("t-mes").innerHTML = `<div class="vazio">O resumo mensal aparece depois do primeiro mês de coleta.</div>`; return; }
  const i = $("f-met").value==="min" ? "prom" : "pmax";
  const temE = M.some(m=>m.ent);
  const fech = M.filter(m=>!/até/.test(m.mes));
  const med = (f) => media(fech.map(f));
  let h = `<table><thead><tr><th>Mês</th>${canais.map(c=>`<th>${nomeCanal(c)}</th>`).join("")}${temE?`<th class="sep">Real ML</th><th>No prazo</th>${PUB?"":"<th>Pedidos</th>"}`:""}</tr></thead><tbody>`;
  M.forEach(m => { h += `<tr><td>${esc(m.mes)}</td>${canais.map(c=>`<td>${num(m[i][c])}</td>`).join("")}` +
    (temE?`<td class="sep">${num(m.ent&&m.ent.real)}</td><td>${m.ent&&m.ent.pct!=null?Math.round(m.ent.pct*100)+"%":"–"}</td>${PUB?"":`<td>${m.ent&&m.ent.n||"–"}</td>`}`:"") + "</tr>"; });
  if (fech.length > 1) h += `<tr><td><b>Média dos meses fechados</b></td>${canais.map(c=>`<td><b>${num(med(m=>m[i][c]))}</b></td>`).join("")}` +
    (temE?`<td class="sep"><b>${num(med(m=>m.ent&&m.ent.real))}</b></td><td><b>${(v=>v==null?"–":Math.round(v*100)+"%")(med(m=>m.ent&&m.ent.pct))}</b></td>${PUB?"":"<td></td>"}`:"") + "</tr>";
  $("t-mes").innerHTML = h + "</tbody></table>";
}

if (!TEM_ENT){ const c = $("card-entregas"); c.parentElement.style.gridTemplateColumns = "1fr"; c.remove(); }
function render(){ const f = F(); textos(f); kpis(f); insights(f); tabela(f); graficos(f); mensal();
  const ce = $("card-entregas"); if (ce) ce.style.display = FR(f) ? "none" : ""; }
document.querySelectorAll(".filtros select").forEach(s => s.addEventListener("change", render));
rodape();
if (!D.prom.length) document.querySelector("main").insertAdjacentHTML("beforeend", `<div class="card vazio">Ainda não há coletas. Rode <code>python prazos.py coletar</code>.</div>`);
else if (window.Chart) render();
else { textos(F()); kpis(F()); insights(F()); tabela(F()); mensal(); }
</script>
</body>
</html>
"""
