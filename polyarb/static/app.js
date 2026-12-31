"use strict";
let mode = new URLSearchParams(location.search).get("mode") === "demo" ? "demo" : "live",
  tab = "discovery",
  archiveTab = "opportunities",
  pairSelected = null,
  pairDetail = null,
  state = null,
  selected = null,
  detail = null,
  filter = "",
  discoveryFilter = "unreviewed",
  discoveryOffset = 0;
const $ = (s) => document.querySelector(s),
  esc = (x) =>
    String(x ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
const n = (x) => Number(x || 0),
  money = (x) =>
    x == null
      ? "—"
      : new Intl.NumberFormat("en-US", {
          style: "currency",
          currency: "USD",
          minimumFractionDigits: 2,
          maximumFractionDigits: 4,
        }).format(n(x));
const fmt = (x) =>
  x ? new Date(x).toLocaleString("zh-CN", { hour12: false, timeZone: "Asia/Taipei" }) : "尚未成功采样";
const statusLabels = {
  proven: "已证明 · 条件性",
  needs_evidence: "缺少历史证据",
  needs_review: "待规则审核",
  needs_human_review: "AI 假设待复核",
  rejected: "已拒绝",
  quote_blocked: "报价受阻",
  deferred_by_book_budget: "本轮未采样",
  positive_conditional_quote: "正收益快照",
  no_positive_size: "无正收益规模",
};
function pill(s) {
  return `<span class="pill ${s === "positive_conditional_quote" || s === "proven" ? "green" : s === "rejected" ? "red" : "amber"}">${esc(statusLabels[s] || s)}</span>`;
}
function toast(t) {
  $("#toast").textContent = t;
  $("#toast").style.display = "block";
  setTimeout(() => ($("#toast").style.display = "none"), 6000);
}
async function api(path, opts={}) {
  const {signal, timeoutMs=12000, ...options}=opts;
  const transport=new AbortController();
  let timer, cancel;
  const deadline=new Promise((resolve,reject)=>{
    const stop=(reason)=>{
      reject(Error(reason));
      transport.abort();
    };
    cancel=()=>stop('read_cancelled');
    timer=setTimeout(()=>stop('read_timeout'),timeoutMs);
  });
  async function response() {
    const r=await fetch(path,{...options,signal:transport.signal});
    let data;
    try { data=await r.json(); }
    catch {
      if(r.ok)throw Error('invalid_research_response');
    }
    if(!r.ok){
      const error=Error(data?.error||'HTTP '+r.status);
      error.status=r.status;
      throw error;
    }
    return data;
  }
  try {
    if(signal?.aborted){cancel();return await deadline;}
    signal?.addEventListener('abort',cancel,{once:true});
    // Bound both the headers and the body, even if a transport ignores abort.
    return await Promise.race([response(),deadline]);
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort',cancel);
  }
}
let dailyCache=null, dailyError=null, dailyFetchedAt=0, dailyRead=null;
let activeRead=null, readError=null;
async function refreshDaily(force) {
  if(mode!=='live'||dailyRead||(!force&&Date.now()-dailyFetchedAt<45000))return;
  const request=new AbortController();
  dailyRead=request;
  try {
    const data=await api('/api/discovery/daily?mode=live',{signal:request.signal});
    if(dailyRead!==request)return;
    dailyCache=data;
    dailyFetchedAt=Date.now();
    dailyError=null;
  } catch(error) {
    if(dailyRead!==request)return;
    dailyError=error.message;
  } finally {
    if(dailyRead===request){
      dailyRead=null;
      if(state?.mode==='live'&&mode==='live'){
        state.daily=dailyCache;
        state.dailyError=dailyError;
        if(!$('#sheet').open)render();
      }
    }
  }
}
function readFeedback(){
  const output=$('#sourceReadStatus');
  if(!output)return;
  output.textContent=activeRead?.mode===mode&&activeRead.manual?'正在读取研究库…':
    readError?'读取失败 · '+actionMessage(readError)+' · 可重试':
    state?.manualReceipt?'已刷新快照 · '+stamp(state.manualReceipt):'';
  if(mode==='live'&&!readError&&!(activeRead?.mode===mode&&activeRead.manual)){
    const phase=dailyRead?'日内汇总读取中':dailyError?'日内汇总读取失败':
      state?.manualReceipt&&dailyFetchedAt?'日内汇总读取于 '+stamp(new Date(dailyFetchedAt).toISOString()):'';
    output.textContent=[output.textContent,phase].filter(Boolean).join(' · ');
  }
}
function refresh(manual=false) {
  if(activeRead?.mode===mode){
    if(manual===true){activeRead.manual=true;readFeedback();}
    return activeRead.promise;
  }
  const request={mode,manual:manual===true,controller:new AbortController()};
  activeRead=request;
  readFeedback();
  request.promise=readState(request);
  return request.promise;
}
async function readState(request) {
  try {
    if(!state){
      $('#notice').hidden=false;
      $('#notice').textContent='正在连接研究服务…';
    }
    const previous=state?.mode===request.mode?state:null;
    const revision=previous?.deployment?.observer&&previous.revision;
    const next=await api('/api/state?mode='+request.mode+(revision?'&revision='+encodeURIComponent(revision):''),
      {signal:request.controller.signal});
    if(activeRead!==request||request.mode!==mode)return;
    const current=next.unchanged?{...previous,...next}:next;
    const changed=previous?.run?.id!==current.run?.id;
    if(previous?.forward?.cohort_id!==current.forward?.cohort_id){
      pairSelected=null;pairDetail=null;
    }
    if(changed&&!$('#sheet').open){selected=null;detail=null;}
    current.daily=request.mode==='live'?dailyCache:null;
    current.dailyError=request.mode==='live'?dailyError:null;
    current.clientReadAt=new Date().toISOString();
    current.manualReceipt=request.manual?current.clientReadAt:previous?.manualReceipt;
    state=current;
    readError=null;
    if(request.mode==='live')void refreshDaily(request.manual);
    if(!$('#sheet').open)render();
    if(!$('#sheet').open&&!selected&&tab==='research'&&archiveTab==='opportunities'){
      const best=rows()[0];
      if(best)void choose(best.id);
    }
  } catch(error) {
    if(activeRead!==request||request.mode!==mode)return;
    readError=error;
    $('#notice').hidden=false;
    $('#notice').textContent='读取研究库失败 · '+actionMessage(error)+(state?' · 保留上次结果':'');
    if(!state)$('#workspace').innerHTML=emptyPanel('连接失败','会自动重试，也可以刷新浏览器。');
  } finally {
    if(activeRead===request){activeRead=null;readFeedback();}
  }
}
function rows() {
  const all = state?.run?.candidates || [];
  const rejected = archiveTab === "rejected";
  return all
    .filter((c) =>
      rejected
        ? [
            "rejected",
            "needs_review",
            "needs_human_review",
            "needs_evidence",
          ].includes(c.review.status)
        : c.review.status === "proven",
    )
    .filter((c) =>
      (
        c.question_a +
        " " +
        c.question_b +
        " " +
        c.status +
        " " +
        (c.quote_error || "")
      )
        .toLowerCase()
        .includes(filter.toLowerCase()),
    )
    .sort(
      (a, b) =>
        Boolean(b.curve) - Boolean(a.curve) ||
        n(b.curve?.best?.net_floor) - n(a.curve?.best?.net_floor),
    );
}
let listFilter = 'all', listLimit = 6;
const icon = (d) => '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.8"><path d="'+d+'"/></svg>';
const right = icon('M9 6l6 6-6 6');
const glyphs = ['M5 3v18M3 5h4M3 19h4M10 12h11M15.5 6.5v11', 'M8 12a4 4 0 0 0 7 3l5-5a4 4 0 0 0-6-6l-3 3M16 12a4 4 0 0 0-7-3l-5 5a4 4 0 0 0 6 6l3-3', 'M3 12a9 9 0 1 0 3-6.7L3 8m0-5v5h5m4-1v5l3 2', 'M4 18V6m0 12h16M8 13l4-4 3 3 6-7'];
const number = x => x == null ? '—' : Number(x).toLocaleString('en-US');
const stamp = (x, options={}) => x ? new Date(x).toLocaleString("zh-CN",{...(options.year?{year:"numeric"}:{}),month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false,timeZone:"Asia/Taipei"}) : '尚未采样';

function checks() {
  return (state.run?.candidates||[]).filter(c=>c.a!==c.b && c.review.status==='proven' && c.status!=='deferred_by_book_budget' && !c.quote_error?.startsWith('metadata_revalidation:'))
    .sort((a,b)=>Boolean(b.curve)-Boolean(a.curve)||n(b.curve?.best?.net_floor)-n(a.curve?.best?.net_floor)||n(b.first_quote)-n(a.first_quote));
}
const names={institutions:'政府与人事',legislation:'立法与弹劾',stocks:'股票与 ETF',consumer:'生活物价',government:'政府运作',science:'科学与数学',energy:'能源价格',sports:'体育总分',politics:'民调',geopolitics:'国际关系',earnings:'企业财报',equities:'股票指数',rates:'利率与通胀',crypto:'加密资产',entertainment:'影视与游戏',other:'其他'};
const domainName={unclassified:'其他',business:'企业经营',conflict:'军事行动',credit:'债务信用',culture:'文娱',diplomacy:'外交',economy:'经济政策',elections:'选举',energy:'能源',health:'公共卫生',institutions:'政府与人事',law:'司法',legislation:'立法与弹劾',science:'科学',technology:'科技',trade:'贸易',transport:'交通与航运',weather:'天气'};
const scopeTitles={
  '7709431':'众议院通过涉及英伟达的弹劾条款，必然也通过了至少一项弹劾条款。两份规则都不要求参议院定罪。',
  '7467889':'内塔尼亚胡担任轮替总理，须由获信任投票通过的政府宣誓就职。这也满足政府设有轮替总理的条件。'
};
async function showLinks(button,trial){
  button.disabled=true;
  try{
    const x=await api('/api/discovery/links?mode=live&id='+encodeURIComponent(trial));
    if(!button.isConnected)return;
    const row=p=>{
      const proof=p.review?.status==='proven';
      const label=p.review?(proof?'已核对方向 · 仅规则':'版本变化 · 待复核'):(p.different_batches?'跨批线索':'同批线索');
      const title=p.review?(proof?scopeTitles[p.a]||p.question_a:p.question_a):p.question_a+' / '+p.question_b;
      return `<details class="hypothesis"><summary><small>${label} · ${p.in_baseline?'旧筛选已选中':'旧筛选未选中'}</small>
        <b>${esc(title)}</b></summary>
        <p>${proof?'只有 A 推出 B。反过来，B 成立时 A 可能不成立。':p.review?'需重新核对规则。':'两份规则里各有对方标题的词。还需排除例外和时间差异。'}</p>
        ${['a','b'].map(k=>{const m=x.rules[p[k]];return `<details><summary>${k.toUpperCase()} · ${esc(m.question)}</summary><p>${esc(m.description)}</p>
          <small>${esc(m._fetched_at)} · ${esc(m._source)}</small></details>`}).join('')}
        </details>`;
    };
    button.nextElementSibling.innerHTML=`<h3>完整规则复查</h3>
      <p>对同一份存档单独检查，不计入 Codex 成绩。这里只查规则，不取价或下单。</p>
      ${x.reviewed_scopes.length?'<h4>标题有共同词的已审核案例</h4>'+x.reviewed_scopes.map(row).join(''):''}
      <h4>标题没有共同关键词</h4>
      <p>互相提及的线索有 ${x.disjoint_leads} 对，其中 ${x.cross_batch} 对分属不同批次。相似条款不能证明套利。</p>
      ${x.entries.map(row).join('')}`;
    button.hidden=true;
  }catch(e){button.disabled=false;toast('暂时无法读取存档。');}
}
function showBridges(d,wide=false) {
  const b=wide?d.comparison:d.cross_domain;
  const status={changed:'规则或状态有变',pending:'等待复核',started:'正在审核',failed:'审核失败',proven:'程序已核实',rejected:'发现反例',needs_review:'证据不足',supported:'模型支持，待验证'};
  const counts=wide?[[ '已读事件',b.screened_events],['额外线索',b.missed],['正收益报价',b.missed_positive]]:[['不同事件',b.events],['跨领域提名',b.nominated],['通过程序验证',b.proven]];
  const readable=(p,text=p.bridge)=>esc(text.replace(/第([0-9]+)项/g,(text,i)=>+i===p.index_a?'合约 A':+i===p.index_b?'合约 B':text));
  const rows=b.entries.map((p,i)=>`
    <details class="hypothesis">
      <summary><small>${wide?(p.in_baseline?'两种方法都选中':'旧筛选未选中'):esc(domainName[p.domain_a]||p.domain_a)+' → '+esc(domainName[p.domain_b]||p.domain_b)} · ${esc(status[p.verdict||p.state]||'待核实')}</small>
        <b>${p.translation?esc(p.translation.title):wide?'初筛假设 · '+readable(p):p.verdict==='rejected'?'可能的反例 · '+readable(p,p.challenge):readable(p)}</b>
        ${p.translation?`<span class="translation">${esc(p.translation.note)}</span>`:''}</summary>
      ${p.translation?`<small>初筛假设</small><p>${readable(p)}</p>`:''}
      <p>A　${esc(p.question_a)}<br>B　${esc(p.question_b)}</p>
      ${!wide&&p.verdict==='rejected'?`<small>待检验的原假设</small><p>${readable(p)}</p>`:`<small>初筛时尝试的反例</small><p>${readable(p,p.challenge)}</p>`}
      <p>若 A 成立而 B 不成立，每组支付为 $0。</p>
      <small>${p.shared?.length?'标题共同词　'+esc(p.shared.join(' · ')):'标题没有共同关键词'}</small>
      ${p.snapshot?`<button class="link proof" data-bridge="${i}">查看独立审核与原始规则 ${right}</button><div class="evidence"></div>`:''}
    </details>`).join('');
  const metrics=`<div class="reportnums">${counts.map(([label,value])=>`<div><small>${label}</small><strong>${number(value)}</strong></div>`).join('')}</div>`;
  const comparison=wide?`
    <p>${esc(stamp(b.created))} · 最近实验 · ${b.screens_completed} / ${b.group_sizes.length} 批</p>
    ${metrics}
    <p>只看标题没有共同关键词的组合，原筛选找到 ${number(b.baseline_disjoint)} 对。Codex 提名 ${number(b.nominated)} 对，其中 ${number(b.missed)} 对是新增线索。</p>
    <p class="bridge-note">额外线索中，${number(b.missed_verdicts.rejected||0)} 对有反例，${number(b.missed_verdicts.needs_review||0)} 对证据不足。${b.missed_proven?number(b.missed_proven)+' 对通过验证，'+number(b.missed_priced)+' 对可定价。':'尚无一对通过验证进入取价。'}</p>
    ${b.pending||b.errors?`<p>仍待复核 ${number(b.pending)} 对，调用出错 ${number(b.errors)} 次。</p>`:''}
    <details id="comparisonScope"><summary>怎样比较这两种方法</summary>
    <p>选取 ${number(b.events)} 个不同事件，每个事件只留一道题。忽略日期和常用词，保留数值、缩写等信息。旧方法在整份清单找出 ${number(b.baseline_pairs)} 对候选。</p>
    <p>共有 ${number(b.disjoint_pairs)} 对标题无共同关键词，其中 ${number(b.screened_disjoint)} 对出现在同一批输入里。模型可以自由组对，无法确认它逐对比较过。提名后另开一次审核，只读完整规则。</p>
    <p>原始提名 ${b.raw} 对，过滤 ${b.raw-b.nominated} 对。即使标题用词不同，事件也可能受同一因素影响。下方逐条标记旧方法是否选中。</p></details>
    <button class="link" id="inspectLinks">查看跨批次规则复查 ${right}</button><section id="ruleLinks"></section>
    <h3>Codex 提名</h3>
    ${rows||'<p>目前还没有符合要求的提名。</p>'}`:`
    <p>${esc(d.date)} · 台北时间　Codex 在 ${number(Object.keys(b.topics).length)} 类合约中寻找必然关系。</p>
    ${metrics}
    <p>完整审核 ${number(b.reviews)} 对，${number(b.verdicts.rejected||0)} 对被否决，${number(b.verdicts.needs_review||0)} 对证据不足。${b.nominated?(b.disjoint?'其中有 '+number(b.disjoint)+' 对提名的标题没有共同关键词。':'当日提名的标题仍有共同关键词。'):''}</p>
    <p class="bridge-note">程序验证通过后才会取价。当日有 ${number(b.priced)} 对可定价，${number(b.positive)} 对达到收益要求。</p>
    ${rows||'<p>暂时没有可展示的线索。</p>'}
    ${b.queries?`<details><summary>Codex 还想找什么</summary>${b.query_details.map(q=>`<p>${esc(q.question)}<br>${esc(q.mechanism)}<br><small>${esc(q.terms.join(' · '))}</small></p>`).join('')}</details>`:''}
    <details><summary>查看搜索范围与计数方式</summary><p>${Object.entries(b.topics).map(([k,v])=>esc(domainName[k]||k)+' '+number(v)).join(' · ')}</p>
    <p>共 ${number(b.searches)} 批，${number(b.new_events)} 个事件首次进入跨领域搜索。主题按合约结算内容粗分，标题去掉数字、日期和常用词再比较。同一件事可能涉及多个领域，事件 ID 不代表独立收益来源。</p>
    <p>提出 ${number(b.queries)} 条后续搜索，按上次搜索带回 ${number(b.followup_cards)} 张合约卡片。跨日审核按各自发生日记录。验证数量只计当日扫描中按相同方向和规则版本重新验证的线索。</p></details>
`;
  sheet(`<h2>跨领域线索</h2>${comparison}
    <button class="link" id="backDay">返回每日发现</button>`);
  $('#backDay').onclick=()=>showDay(d);
  if(wide)$('#inspectLinks').onclick=e=>showLinks(e.currentTarget,b.id);
  document.querySelectorAll('[data-bridge]').forEach(btn=>btn.onclick=async()=>{
    const p=b.entries[+btn.dataset.bridge];
    btn.disabled=true;
    try{
      const x=await api('/api/discovery/bridge?mode=live&key='+encodeURIComponent(p.key));
      if(!btn.isConnected)return;
      const a=x.review.answer||{};
      btn.nextElementSibling.innerHTML=`<h3>独立审核</h3><p>${esc(a.rationale||x.review.reason)}</p>
        <p>${esc(a.counterexample_attempt)}</p>
        ${['a','b'].map(k=>{
          const m=x.frozen_markets[k];
          return `<details><summary>${k.toUpperCase()} · ${esc(m.question)}</summary><p>${esc(m.description)}</p>
          <small>${esc(m._fetched_at)} · ${esc(m._source)}<br>${esc(p['rule_hash_'+k])}</small></details>`;
        }).join('')}
        <details><summary>完整记录与补充条款</summary><pre>${esc(JSON.stringify(x,null,2))}</pre></details>`;
      btn.hidden=true;
    }catch(e){btn.disabled=false;toast('暂时无法读取这条规则记录。')}
  });
}

function timingNote(t){
  if(!t?.probe)return '';
  const r=t.totals,x=t.probe.asynchronous_books;
  return `<details id="timingNote"><summary>如果多允许几秒时间差呢？</summary>
    <p>单独实验 · ${esc(stamp(t.probe.ended))}。回放 ${number(r.pairs)} 次取价，保持盘口年龄、网络延迟和本地收取时间差限制。</p>
    <div class="reportnums">${[['原标准',r.strict],['相差 5 秒内',r.s5],['相差 10 秒内',r.s10]].map(([title,v])=>`<div><small>${title}</small><strong>${v.priced}</strong><small>达标 ${v.positive} 次</small></div>`).join('')}</div>
    <p>大数字是能计算成本的次数。原标准下，测试相同仓位、取消预留后有 ${r.without_reserve} 次达到收益门槛。</p>
    <p>另对 ${t.probe.first.pairs} 对组合连续读取两次。第一次有 ${x.first_blocked} 对不同步，其中 ${x.same_depth} 对再读时卖盘没变，${x.same_depth_and_timestamps} 对连两边时间戳也没变。可能是盘口平静，也可能读到了旧数据。只有 ${x.strict_recovery} 对在第二次按原标准算出了成本。实验不会发单。</p></details>`;
}
function quoteQualityTable(quality) {
  const columns=[['请求','requests'],['事件组','groups'],['初始可定价','initial'],['推送补回','recovered'],['最终可定价','priced'],['达标','positive']];
  const rows=[['首次',quality.first],['回访',quality.revisit]];
  return coverageTable(rows,columns,'取价')+
    '<p class="smallcopy">每次请求只记一次。初始快照和同轮推送使用同一批请求，推送有额外观察时间。事件组按公开 ID 去重，可能在两行重叠。</p>';
}
function qualityBreakdown(q){
  if(!q)return '<p>没有逐对取价记录，分阶段结果未知。</p>';
  const fields=Object.keys(q.by_topic).sort((a,b)=>q.by_topic[b].first.requests-q.by_topic[a].first.requests);
  const labels={stale_book:'盘口过旧',asynchronous_books:'两腿不同步',empty_ask_book:'缺少卖盘',
    orderbook_unavailable:'盘口缺失',request_latency_exceeded:'请求延迟超限',
    'no_feasible_size:':'无合规规模，未列明细','no_feasible_size:below_minimum_cash':'低于最小金额',
    'no_feasible_size:below_minimum_cash,over_budget':'最低金额与预算冲突'};
  const reasons=Object.entries(q.reasons||{}).sort((a,b)=>b[1].initial-a[1].initial)
    .map(([key,counts])=>[labels[key]||statusLabels[key]||key,counts]);
  return `<section id="requestQuality"><div class="reporthead">
    <h3>同步报价找回了多少次定价？</h3>
    <select id="quoteSector" aria-label="查看领域的取价结果"><option value="">全部领域</option>
      ${fields.map(key=>`<option value="${esc(key)}">${esc(funnelNames[key]||key)}</option>`).join('')}</select></div>
    <div id="quoteLanes">${quoteQualityTable(q)}</div>
    ${q.unknown_rounds?`<p>${number(q.unknown_rounds)} 轮缺少可核对的补价或阻塞记录。受影响的初始数、补回数及全日原因分解未知。</p>`:''}
    ${reasons.length?`<details id="quoteCauses"><summary>全领域 · 哪些问题仍在阻塞定价？</summary>
      ${coverageTable(reasons,[['初始受阻','initial'],['同轮补回','recovered'],['仍受阻','remaining']],'记录原因')}
      <p>失败原因仅保存到轮次，无法按领域拆分。每次请求只计首个拦截原因。</p></details>`:''}
  </section>`;
}
function revisitStudy(study){
  if(!study)return '<p>无法核对轮次先后顺序或逐对记录，回访对照未知。</p>';
  if(!study.baseline.requests)return '<p>当天没有可比较的回访记录。</p>';
  const {baseline,policy,breadth:b}=study;
  const pairs=b?`去重有价对 ${number(b.baseline_pairs)} → ${number(b.policy_pairs)}`:'去重覆盖未知';
  const rate=row=>(100*row.priced/row.requests).toFixed(1)+'%';
  return `<details id="revisitStudy"><summary>回访可定价率 ${rate(baseline)} → ${rate(policy)} · ${pairs}</summary>
    <p>用已记录的回访做历史回放，每轮最多取 6 次。候选排序保留前两次，再优先选不同事件组和上次有价的组合。首次取价全部保留，单独统计。</p>
    ${coverageTable([['原顺序',baseline],['候选排序',policy]],[['回访','requests'],['可定价','priced'],['去重对','pairs'],['事件组','groups'],['其他领域有价','other_classified_priced'],['达标','positive']],'顺序')}
    ${b?`<div id="revisitBreadth"><b>哪些组合真正增加了覆盖？</b>
      <p>首次请求已定价 ${number(b.first_priced_pairs)} 对。计入回访后，同一市场对当天只算一次。候选排序比原顺序多覆盖 <b>${number(b.gained)}</b> 对，少覆盖 <b>${number(b.lost)}</b> 对。可定价事件组 ${number(b.baseline_groups)} → ${number(b.policy_groups)}，排除未知组。</p></div>`:''}
    <p>其他领域仅计已分类且排除体育与加密的请求。回放限于已记录的组合，实际采集继续使用原排序。</p></details>`;
}
const arrivals={debut:'首轮新对',later_pair:'后来新对',revisit:'回访',tied:'同轮两类',never:'尚未有价'};
function legReview(r){
  if(!r)return '';
  if(r.state!=='recorded')return `<p class="recovery">首次有价路径未知 · 无法核对所选日和前三天的记录（${esc(r.reason)}）。</p>`;
  const first=r.lanes.debut, c=r.comparison;
  const rows=[['归档前六',c.recorded],['近期有价优先',c.recent],['覆盖优先',c.explore]];
  return `<section id="legReview">
    <small>仅 ${esc(r.through)} · 台北时间 · ${number(r.rounds)} 轮</small>
    <h3>${number(r.new_groups)} 个新组，第一次有价靠什么？</h3>
    <p>当天首次取价 ${number(r.first)} 对，其中 ${number(first.requests)} 对出现在新组首轮。点选下方路径查看原始方向和轮次。</p>
    <div class="pathChoices">${Object.entries(arrivals).map(([key,name])=>`<button data-arrival="${key}" aria-pressed="false" ${r.arrival[key]?'':'disabled'}>${name}<strong>${number(r.arrival[key])}</strong></button>`).join('')}</div>
    <details id="legComparison"><summary>同样的回访名额，换顺序能多覆盖吗？</summary>
      ${coverageTable(rows,[['回访','requests'],['回访有价','priced'],['有价对','day_priced_pairs'],['有价组','day_priced_groups'],['其他领域有价','other_classified_priced']],'顺序')}
      <p>按归档行序回放，每轮最多 6 次回访，不代表网络发包先后。计入全部首次请求后，按当天去重统计有价对及有价组。其他领域只计已分类且排除体育和加密的有价回访。历史回放不能预测实际成交。</p>
      <p>新组首轮有 ${number(first.prior[0])} 对在前三天和当天更早轮次里两条买腿都未见同方向请求。未见记录不能证明市场没有更新，也不能推断规则版本相同。</p>
    </details>
    <small>“后来新对”指同组后来的首次请求。“同轮两类”指新对和回访在同一轮首次有价。回访也可能发生在组标签首轮。事件组按归档标签划分，可能共享标的。首次标记核对保留的历史请求，旧记录不计入四天的报价。</small>
  </section>`;
}
function openPricePaths(date){
  if(mode!=='live'||!state.deployment?.price_paths)return;
  sheet(`<small>广域采集器 · 台北时间</small><div class="reporthead"><h2>补价覆盖了哪些事件？</h2>
    <input type="date" id="pathDate" value="${esc(date)}" aria-label="台北日期"><select id="pathDays" aria-label="统计天数"><option value="4">截至所选日的四天</option><option value="1">仅所选日</option></select></div>
    <div id="pathReport" aria-live="polite"></div>`);
  const host=$('#pathReport'),period=$('#pathDays'),calendar=$('#pathDate');
  let active;
  async function load(){
    active?.abort();
    const token=active=new AbortController();
    const valid=()=>active===token&&host.isConnected&&mode==='live'&&$('#sheet').open;
    date=calendar.value;
    if(!date){host.textContent='请选择日期。';return;}
    host.innerHTML='<p>正在核对逐对记录、补价归因及归档顺序…</p>';
    try{
      const q=new URLSearchParams({date,mode:'live',days:period.value});
      const d=await api('/api/research/price-paths?'+q,{signal:token.signal});
      if(!valid())return;
      if(d.state==='recorded')return render(d);
      host.innerHTML=`<p>${esc(d.begin)} 至 ${esc(d.through)} · ${d.state==='empty'?'没有留存记录。':'缺少完整记录或归档相互矛盾，无法核对覆盖。'} ${esc(d.reason||'')}</p>`;
    }catch(err){
      if(!valid())return;
      host.innerHTML='<p>读取失败 · '+esc(actionMessage(err))+'</p>';
    }
    host.insertAdjacentHTML('beforeend','<button class="link" id="retryPaths">重新读取</button>');
    $('#retryPaths').onclick=load;
  }
  function render(d){
    const kinds={only_follow:'仅靠补价',earlier:'补价更早',snapshot:'初始快照先有价',never:'始终无价'};
    const topics=[...new Set(d.items.map(x=>x.topic))].sort();
    const name=t=>t==='mixed'?'多领域':funnelNames[t]||t;
    const g=d.groups,rest=g.snapshot+g.earlier;
    const subjectData=d.subjects,subjects=subjectData?.buckets||[];
    const byGroup=new Map(subjects.flatMap((b,i)=>b.groups.map(key=>[key,i])));
    const seenSubjects=new Set(),timeline=[];
    for(const day of Object.keys(d.rounds_by_day).sort()){
      const today=d.items.filter(x=>x.new_group&&x.first_day===day);
      const ids=new Set(today.map(x=>byGroup.get(x.group)).filter(i=>i!==undefined));
      const newCount=[...ids].filter(i=>!seenSubjects.has(i)).length;
      timeline.push([day,{groups:today.length,subjects:ids.size,fresh:newCount,
        unknown:today.filter(x=>!byGroup.has(x.group)).length}]);
      for(const i of ids)seenSubjects.add(i);
    }
    const duplicates=subjects.filter(b=>b.groups.length>1);
    const subjectDetails=!subjectData?'<p>当前版本未提供标的核查。</p>':
      !subjectData.groups?'<p>所选窗口没有首次取价组。</p>':
      `<details id="pathSubjects"><summary>新组里有哪些重复标的？</summary>
        <p>首次取价 ${number(subjectData.groups)} 组 · 能识别 ${number(subjectData.classified)} 组 · 无法识别 ${number(subjectData.groups-subjectData.classified)} 组</p>
        ${subjectData.classified?`<p>按组内首条标题，涉及 <b>${number(subjects.length)}</b> 个标的或对阵，<b>${number(subjects.filter(x=>x.priced).length)}</b> 个在窗口内有过报价。</p>`:''}
        ${coverageTable(timeline,[['新组','groups'],['标的','subjects'],['首次出现','fresh'],['未识别组','unknown']],'台北日期')}
        <p>仅比较本窗口首次取价组的标题。按加密资产、股票名称和代码、双方对阵归类。同一标的可有不同日期、门槛或场次。首次出现仅限本窗口，不代表经济独立或规则相同。</p>
        <div class="subjectLinks">${duplicates.map((b,i)=>`<button class="link" data-subject="${i}">${esc(b.subject)} · ${number(b.groups.length)} 组，${number(b.priced)} 有价</button>`).join('')}</div>
      </details>`;
    const sectors=topics.map(t=>{
      const entries=d.items.filter(x=>x.topic===t),fresh=entries.filter(x=>x.new_group);
      return [name(t),{attempts:entries.reduce((n,x)=>n+x.attempts,0),groups:entries.length,
        fresh:fresh.length,quoted:fresh.filter(x=>x.kind!=='never').length,
        added:fresh.filter(x=>x.kind==='only_follow').length}];
    }).sort((a,b)=>b[1].attempts-a[1].attempts);
    const summary=[['事件组',g],['其中首次取价组',d.new],['其中多事件标签',d.composite],['无向市场对',d.pairs]];
    const cols=[['快照先有价','snapshot'],['补价更早','earlier'],['仅靠补价','only_follow'],['始终无价','never']];
    host.innerHTML=`<p>${esc(d.begin)} 至 ${esc(d.through)} · 截至归档 ${stamp(d.last_publication)} · 读取于 ${stamp(d.read_at)}</p>
      ${d.missing_days.length?'<p class="recovery">缺少日期记录 · '+esc(d.missing_days.join('、'))+'。以下只统计已留存部分。</p>':''}
      <div class="reportnums" id="pathTotals">${[['初始快照有价组',rest],['计入补价后',rest+g.only_follow],['仅靠补价的组',g.only_follow]].map(([k,n])=>`<div><small>${k}</small><strong>${number(n)}</strong></div>`).join('')}</div>
      <p>只看初始快照也能覆盖 ${number(rest)} 组，其中 ${number(g.earlier)} 组靠推送更早得到价格。另有 ${number(g.only_follow)} 组只在推送补价时有价，其中 ${number(d.new.only_follow)} 组在本窗口首次发起取价。</p>
      ${legReview(d.leg_history)}
      ${d.retention?`<div class="researchnote" id="pathRetention">
        <b>首次有价的轮次仍有索引 · ${number(d.retention.first_indexed)} / ${number(d.retention.first_priced)} 组</b>
        <p>有轮次和市场表索引的 ${number(d.retention.indexed_rounds)} 轮，涉及 ${number(d.retention.indexed_prices)} / ${number(d.initial+d.recovered)} 次历史定价。索引存在不保证原始盘口齐全。</p>
        <button class="link" id="pathInspect" aria-pressed="false">查看最近 8 轮有补价线索的 ${number(d.retention.inspectable)} 组</button>
        <small>仅查窗口内、留有 30 个时点索引的时效补价。优先同向样本，打开时再验证。</small>
      </div>`:'<p>当前服务未提供历史索引，留存范围未知。</p>'}
      ${subjectDetails}
      <details id="pathSectors"><summary>首次取价来自哪些领域？</summary>
        <p>只统计有组标签的请求。新组按采集器首次取价标记，组内任意一对在窗口内有价即计一次。不同期限和门槛可能共用一个经济事件。</p>
        ${coverageTable(sectors,[['全部请求','attempts'],['事件组','groups'],['新组','fresh'],['新组有价','quoted'],['新组仅靠补价','added']])}
      </details>
      <details id="pathScope"><summary>统计口径和观察空档</summary>
        ${coverageTable(summary,cols,'统计单位')}
        <p>同一批 ${number(d.requests)} 次请求，初始有价 ${number(d.initial)} 次，同轮补回 ${number(d.recovered)} 次。窗口按初始快照日期划分，包含尚未结束的日期时结果会变。按轮次比较，同轮先计初始快照。未定价保留未知收益。</p>
        <p>从 ${stamp(d.first_start)} 开始的 ${number(d.rounds)} 轮 · 有效观察 ${number(d.observed_seconds)} / 请求 ${number(d.requested_seconds)} 秒。未完整结束 ${number(d.rounds-(d.states.completed||0))} 轮，只有非完整补价记录支持的组 ${number(d.incomplete_only)} 个。</p>
        <p>具备可核对的版本摘要与发布时间的轮次 · ${number(d.revision_receipts)} / ${number(d.rounds)}。早期记录仅按入库时间和留存字段核查，不能还原未保存的规则版本。</p>
        <p>事件组来自归档标签，不能保证经济独立。未分类请求 ${number(d.unclassified)} 次，不计入组。首次标记来自采集库。原调度与后续请求保持不变，补价使用额外时间。历史有价不等于盈利或现在可交易。</p>
      </details>
      <div class="review-tools">
        <select id="pathKind" aria-label="价格来源">${Object.entries(kinds).map(([k,v])=>`<option value="${k}">${v} · ${number(g[k])}</option>`).join('')}<option value="">所有路径</option></select>
        <select id="pathTopic" aria-label="按领域筛选"><option value="">所有领域</option>${topics.map(t=>`<option value="${esc(t)}">${esc(name(t))}</option>`).join('')}</select>
        <select id="pathNew" aria-label="首次取价组"><option value="">所有事件组</option><option value="1">窗口内首次取价</option></select>
        ${subjectData?.groups?`<select id="pathSubject" aria-label="按首次取价标的筛选"><option value="">不限标的</option>
          ${subjectData.groups>subjectData.classified?'<option value="unknown">未识别的新组</option>':''}
          ${subjects.map((b,i)=>`<option value="${i}">${esc(b.subject)} · ${number(b.groups.length)} 新组</option>`).join('')}</select>`:''}
      </div><div id="pathEntries"></div>`;
    if(!g.only_follow)$('#pathKind').value='';
    const list=$('#pathEntries');
    let page=0,arrival="";
    const showWitness=(w,title)=>`<p>${title} · 第 ${number(w.index)} 轮 · NO(${esc(w.a)}) + YES(${esc(w.b)})<br>
      <small>初始快照 ${stamp(w.at)} · 归档 ${stamp(w.published)} · ${esc(w.run)}${w.indexed==null?'':w.indexed?' · 有轮次和市场表索引':' · 缺轮次或市场表索引'}</small><br>
      ${w.reason?'初始受阻 · '+esc(followStatus(w.reason))+' · ':''}${esc(w.stream_state)} · 有效观察 ${number(w.seconds)} 秒</p>`;
    function draw(){
      const k=$('#pathKind').value,t=$('#pathTopic').value,only=$('#pathNew').value;
      const inspectOnly=$('#pathInspect')?.getAttribute('aria-pressed')==='true';
      const which=$('#pathSubject')?.value||'';
      const accepts=x=>!which||(x.new_group&&(which==='unknown'?!byGroup.has(x.group):byGroup.get(x.group)===Number(which)));
      host.querySelectorAll('[data-arrival]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.arrival===arrival)));
      const all=d.items.filter(x=>(!arrival||d.leg_history.arrival_groups[x.group]===arrival)&&accepts(x)&&(!inspectOnly||x.inspect)&&(!k||x.kind===k)&&(!t||x.topic===t)&&(!only||x.new_group));
      if(inspectOnly)all.sort((x,y)=>Date.parse(y.inspect.at)-Date.parse(x.inspect.at));
      const shown=all.slice(page*6,page*6+6);
      list.innerHTML=`${arrival?`<button class="link" id="clearArrival">${esc(date)} · ${arrivals[arrival]} × 清除路径</button>`:''}<div class="sectionhead"><small id="pathCount">${number(all.length)} 个事件组 · 第 ${page+1} 页</small>
        <div><button id="pathPrev" class="link" ${page?'':'disabled'}>上一页</button>
        <button id="pathNext" class="link" ${page*6+6<all.length?'':'disabled'}>下一页</button></div></div>
        ${shown.map((x,i)=>`<details class="pathRow"><summary>${esc(name(x.topic))} · ${esc(x.title||x.group)} · ${esc(kinds[x.kind])}${x.new_group?' · 新组':''}</summary>
          ${x.title?'<p>'+esc(x.group)+' · 组内标题示例取自 '+esc(x.title_day)+'，未必对应下方两腿。</p>':''}
          <small>涉及 ${number(x.pairs)} 对 · ${number(x.attempts)} 次请求</small>
          ${showWitness(x.witness,x.kind==='never'?'首个受阻样本':x.kind==='snapshot'?'首次有价快照':'首次有价补回')}
          ${x.other_source?showWitness(x.other_source,x.other_source.first_request?'同轮另有新对定价':'同轮另有回访定价')+
              (state.actions?.workbench?`<button class="link" data-also="${i}">带入同轮另一对核查规则 ${right}</button>`:''):''}
          ${x.kind==='earlier'?showWitness(x.snapshot,'其后首次有价快照')+(x.witness.a===x.snapshot.a&&x.witness.b===x.snapshot.b?'':'<p>这两条样本的市场对或方向不同，只能比较事件组的首次有价轮次。</p>'):''}
          ${x.inspect?`<div class="researchnote">
            <b>${x.inspect.run===x.witness.run?'同轮补价':'后续补价'} · ${x.inspect.same_direction?'相同双腿与方向':'仅同组，市场对或方向不同'}</b>
            <p>${stamp(x.inspect.at)} · NO(${esc(x.inspect.a)}) + YES(${esc(x.inspect.b)})</p>
            <button class="link" data-inspect="${i}" data-round="${esc(x.inspect.run)}" data-a="${esc(x.inspect.a)}" data-b="${esc(x.inspect.b)}">核查这次补价 ${right}</button></div>`:''}
          <small>展示首个匹配样本。组内多对可能同时有价，归档时间不是成交时间。</small>
          ${state.actions?.workbench?`<button class="link" data-path="${i}">带入原方向核查规则 ${right}</button>`:''}</details>`).join('')||'<p>没有符合筛选条件的事件组。</p>'}`;
      if(arrival)$('#clearArrival').onclick=()=>{arrival='';page=0;draw();};
      $('#pathPrev').onclick=()=>{page--;draw();};
      $('#pathNext').onclick=()=>{page++;draw();};
      list.querySelectorAll('[data-inspect]').forEach(btn=>btn.onclick=()=>{
        const x=shown[Number(btn.dataset.inspect)];
        openFollow({link:x.inspect,date,first:x.witness});
      });
      list.querySelectorAll('[data-also]').forEach(btn=>btn.onclick=()=>{
        const w=shown[Number(btn.dataset.also)].other_source;
        openWorkbench(w.a,w.b);
      });
      list.querySelectorAll('[data-path]').forEach(btn=>btn.onclick=()=>{
        const w=shown[Number(btn.dataset.path)].witness;
        openWorkbench(w.a,w.b);
      });
    }
    const inspect=$('#pathInspect');
    const subjectFilter=$('#pathSubject');
    host.querySelectorAll('[data-arrival]').forEach(btn=>btn.onclick=()=>{
      if(inspect?.getAttribute('aria-pressed')==='true')inspect.click();
      if(subjectFilter)subjectFilter.value='';
      for(const id of ['#pathKind','#pathTopic','#pathNew'])$(id).value='';
      arrival=arrival===btn.dataset.arrival?'':btn.dataset.arrival;
      page=0;draw();list.scrollIntoView({block:'start'});
    });
    if(subjectFilter)subjectFilter.onchange=()=>{page=0;draw();};
    host.querySelectorAll('[data-subject]').forEach(btn=>btn.onclick=()=>{
      if(inspect?.getAttribute('aria-pressed')==='true')inspect.click();
      for(const id of ['#pathKind','#pathTopic','#pathNew'])$(id).value='';
      arrival='';
      subjectFilter.value=String(subjects.indexOf(duplicates[Number(btn.dataset.subject)]));
      page=0;draw();subjectFilter.scrollIntoView({block:'center'});
    });
    if(inspect)inspect.onclick=()=>{
      arrival='';
      if(subjectFilter)subjectFilter.value='';
      const active=inspect.getAttribute('aria-pressed')!=='true';
      inspect.setAttribute('aria-pressed',String(active));
      inspect.textContent=active?'显示全部事件组':'查看最近 8 轮有补价线索的 '+number(d.retention.inspectable)+' 组';
      for(const id of ['#pathKind','#pathTopic','#pathNew'])$(id).value='';
      page=0;draw();list.scrollIntoView({block:'start'});
    };
    for(const id of ['#pathKind','#pathTopic','#pathNew'])$(id).onchange=()=>{page=0;draw();};
    draw();
  }
  calendar.onchange=period.onchange=load;
  load();
}

function showDay(d){
  const p=d.price_stages;
  const sectors=Object.entries(d.new_group_topics||{}).sort((a,b)=>b[1]-a[1]);
  const top=Math.max(1,...sectors.map(([,count])=>count));
  const examples=(d.new_events||[]).filter(e=>e.title).reverse();
  const q=d.request_quality;
  sheet(`<div class="reporthead"><h2>每日发现</h2><input type="date" id="reportDate" aria-label="选择台北日期" max="${esc(state.daily.date)}" value="${esc(d.date)}"></div>
    <p>台北时间 · 有逐对明细的扫描共 ${number(d.rounds)} 轮。完成轮次按初始快照归日，读取于 ${stamp(d.read_at)}。</p>
    ${d.legacy?`<div class="recovery"><b>另有 ${number(d.legacy.rounds)} 轮早期记录</b><p>两种记录共 ${number(d.rounds+d.legacy.rounds)} 轮，首次取价共 ${number(d.first+d.legacy.first)} 对。早期记录含 ${number(d.legacy.first)} 对首次取价和 ${number(d.legacy.repeats)} 次回访，无法完整拆分首次可定价数量。以下扫描指标只统计有明细的轮次。</p></div>`:''}
    ${d.cross_domain?`<button class="link" id="dayBridges">查看跨领域线索 ${right}</button>`:''}
    ${d.rounds?`<div class="reportnums">${[['新增事件组',d.new_groups],['其中可定价',d.priced_groups??'—'],['其中正收益',(d.new_events||[]).filter(e=>e.positive).length]].map(([title,value])=>`<div><small>${title}</small><strong>${value==='—'?value:number(value)}</strong></div>`).join('')}</div>
    <p>同一场比赛的多条总分线只算一个事件组。不同事件也可能受同一因素影响。</p>
    ${state.deployment?.price_paths&&mode==='live'?'<button id="dayPaths" class="link">哪些事件靠补价获得价格？ '+right+'</button>':''}
    ${qualityBreakdown(q)}
    ${revisitStudy(d.revisit_replay)}
    ${p?`<h3>差价消失在哪一步？</h3>
    <p>有成本明细的 ${number(p.rounds)} 轮里，${number(p.requests||0)} 次取价有 ${number(p.priced||0)} 次满足双边试算条件。按请求统计，含回访。</p>
    ${p.priced?`<div class="reportnums">${[['扣费前有差价',p.gross],['扣费后有差价',p.after_fees],['预留后达标',p.qualified]].map(([label,count])=>`<div><small>${label}</small><strong>${number(count||0)}</strong></div>`).join('')}</div>`:'<p>可定价样本不足，收益未知。</p>'}
    ${p.priority_requests?`<p>回访中，优先查价的 ${number(p.priority_requests)} 次有 ${number(p.priority_priced||0)} 次可定价，常规轮查的 ${number(p.rotation_requests||0)} 次有 ${number(p.rotation_priced||0)} 次可定价。</p>`:''}
    ${p.no_stream_interval?`<p>其中 ${number(p.no_stream_interval)} 轮没有可核实的持续推送时长。单次快照仍单独核验。</p>`:''}` : ''}
    ${sectors.length?`<h3>新事件来自哪里</h3>
    <div class="sectors">${sectors.map(([name,count])=>`<div><span>${esc(names[name]||name)}</span><progress value="${count}" max="${top}"></progress><b>${number(count)}</b></div>`).join('')}</div>`:''}
    ${examples.length?`<details id="newEvents"><summary>查看有标题记录的 ${examples.length} 个新事件</summary>${examples.map(e=>`<p><b>${esc(names[e.topic]||e.topic)} · ${e.positive?'有正收益':e.priced?'可定价':'暂无有效报价'}</b><br>${esc(e.title)}<br><small>${esc(e.group)}</small></p>`).join('')}</details>`:''}
    <h3>从合约到组合</h3>
    <p>新见 ${number(d.new_markets)} 份合约，首次取价 ${number(d.first)} 对。首轮可定价 ${displayCount(q?.first.priced)} 对，后续回访才可定价 ${displayCount(q?.later_priced)} 对。日内合计 ${number(d.first_priced)} 对可定价，${number(d.first_positive)} 对达标。</p>
    ${Object.keys(d.event_errors||{}).length?`<p>部分主题读取失败，已保留进度。受影响的目录包括 ${esc(Object.keys(d.event_errors).join('、'))}。</p>`:''}
    ${d.held_compute?`<p>另有 ${number(d.held_compute)} 对 GPU 租金合约待核实。指数失效时，两个合约可能采用不同的替代来源，暂不计入取价。</p>`:''}
    <h3>把旧组合的复查也算进来</h3>
    <p>共取价 ${number(d.attempts)} 次，涉及 ${number(d.unique)} 对不同组合，其中 ${number(d.priced)} 对能定价，${number(d.positive)} 对出现过正收益报价。按保守假设，两边模拟成交后仍通过收益要求的有 ${number(d.paired)} 对。</p>
    ${d.blocked_requests && d.attempts?`<p>按取价次数统计，报价过旧 ${number(d.blocked_requests.stale_book||0)} 次，两边时间不同步 ${number(d.blocked_requests.asynchronous_books||0)} 次。这些记录无法判断收益。</p>`:''}
    <p>另有 ${number(Math.round(d.covered_seconds))} 秒有效盘口跟踪。同一对反复更新不增加新组合数。模拟结果不代表已实现利润。</p>`:'<p>这一天尚无带逐对明细的扫描记录。</p>'}
    ${timingNote(d.timing)}
    <h3>Codex 规则审核</h3>
    ${d.disjoint?`<p>无共同关键词实验中，模型今天看了 ${number(d.disjoint.events)} 个事件，其中 ${number(d.disjoint.first_in_experiments)} 个首次进入这项实验。提名 ${d.disjoint.nominated} 对，旧筛选没有选中的有 ${d.disjoint.outside_baseline} 对。</p>`:''}
    <p>已用 ${number(d.codex_slots??d.codex_calls)} 个名额，提名 ${number(d.codex_nominated)} 对，完整审核有结论 ${number(d.codex_reviews)} 对，支持 ${number(d.codex_verdicts.supported||0)} 对，失败 ${number(d.codex_errors)} 次。模型建议还需程序独立验证。${d.codex_daily_cap==null?'每日审核额度未知，无法从此页确认后台是否启用。':d.codex_daily_cap?'后台每日最多 '+number(d.codex_daily_cap)+' 次。':'后台自动审核未启用。'}</p>
    ${d.last_index?.possible_directions!=null?`<details><summary>为什么没有把所有组合都拿去报价？</summary><p>最近一轮开始时，扩展规则库按门槛能列出 ${number(d.last_index.possible_directions)} 个方向，还有 ${number(d.last_index.unrequested_at_start)} 对未取价。它们需要刷新规则和盘口，过期、不同步或深度不足都会被拦下。不同门槛可能属于同一场比赛。</p></details>`:''}`);
  if($('#dayPaths'))$('#dayPaths').onclick=()=>openPricePaths(d.date);
  if($('#dayBridges'))$('#dayBridges').onclick=()=>showBridges(d);
  const sector=$('#quoteSector');
  if(sector)sector.onchange=()=>{
    $('#quoteLanes').innerHTML=quoteQualityTable(sector.value?q.by_topic[sector.value]:q);
  };
  const date=$('#reportDate');
  date.onchange=async()=>{
    if(!date.value||!date.validity.valid)return;
    date.disabled=true;
    try{
      const selectedDay=await api('/api/discovery/daily?mode=live&date='+encodeURIComponent(date.value));
      if(date.isConnected && $('#sheet').open)showDay(selectedDay);
    }catch(e){date.disabled=false;toast('暂时无法读取该日期。')}
  };
}

function displayCount(value) {
  return value == null ? '未知' : number(value);
}
function statTiles(items) {
  return items.map(([label,value])=>`<div><small>${esc(label)}</small><strong>${esc(value)}</strong></div>`).join('');
}
function runMetrics(r, daily) {
  const hasDaily = daily?.rounds > 0;
  const pending=!daily&&!!dailyRead;
  const unavailable=!daily&&!!dailyError;
  const valid = r?.valid_quotes, attempts = r?.quote_attempts;
  const rate = attempts > 0 && valid != null ? (100 * valid / attempts).toFixed(1)+'%' : '未知';
  const counts = r?.candidates?.reduce((all,candidate)=>{
    const key=candidate.review?.status||'未知';
    all[key]=(all[key]||0)+1;
    return all;
  },{}) || {};
  const items = Object.entries(daily?.by_topic||{}).sort((a,b)=>b[1].unique-a[1].unique);
  const max = Math.max(1,...items.map(([,row])=>row.unique));
  const categories = items.length ? items.slice(0,8).map(([label,count])=>
    `<div><span>${esc(names[label]||label)}</span><progress aria-label="${esc(names[label]||label)}组合" value="${esc(count.unique)}" max="${max}"></progress><b>${displayCount(count.unique)}</b></div>`).join(''):
    pending?'<p>日内汇总读取中…</p>':unavailable?'<p>未读到日内汇总，覆盖范围未知。</p>':'<p>暂无可归类的日内组合记录。</p>';
  const errors = Object.entries(r?.quote_reasons||{}).filter(([code])=>!['no_positive_size','positive_conditional_quote'].includes(code)).sort((a,b)=>b[1]-a[1]);
  const blockers = errors.length ? errors.slice(0,6).map(([code,count])=>`<div><dt>${esc(statusLabels[code]||({not_sampled_in_this_round:'本轮未取价'}[code])||reasonText(code)[0])}</dt><dd>${displayCount(count)}</dd></div>`).join(''):
    '<div><dt>已记录的排除原因</dt><dd>未知</dd></div>';
  return `<div class="research-grid">
    <section class="panel padded"><h3>今日市场覆盖</h3><small>${esc(daily?.date||(pending?'读取中':'台北日期未知'))} · 有逐对明细的完成轮次</small>
      <button class="link" id="coverageFunnel">查看研究漏斗 ${right}</button>
      <div class="compact-stats">${statTiles([
        ['新见合约',displayCount(hasDaily ? daily.new_markets : null)],
        ['首次取价事件组',displayCount(hasDaily ? daily.new_groups : null)],
        ['首次取价对',displayCount(hasDaily ? daily.first : null)],
        ['回访请求',displayCount(hasDaily ? daily.repeats : null)]
      ])}</div><div class="sectors">${categories}</div><small>类别按日内无向组合去重，事件组为公开 ID 代理，经济独立性未知。</small></section>
    <section class="panel padded"><h3>最近一轮 · 核验与报价</h3>
      <div class="compact-stats">${statTiles([
        ['目录 / 合格',displayCount(r?.catalog_count)+' / '+displayCount(r?.eligible_count)],
        ['候选方向',displayCount(r?.candidates?.length)],
        ['有效报价 / 尝试',displayCount(valid)+' / '+displayCount(attempts)],
        ['可定价率',rate]
      ])}</div>
      <p class="smallcopy">规则结论 ${Object.keys(counts).length ? Object.entries(counts).map(([key,count])=>esc(statusLabels[key]||key)+' '+displayCount(count)).join(' · ') : '未知'}</p>
      <dl class="fact-list compact-list">${blockers}</dl></section></div>`;
}
function observerCompatibility(deployment){
  if(!deployment?.observer)return '';
  const missing=[];
  if(deployment.prerequisites!==true)missing.push('跨事件前置条件');
  if(deployment.follow_selection!==true)missing.push('补价选样');
  return missing.length?`<p id="observerCompatibility" role="status"><b>观察服务功能受限</b> · 当前未提供${missing.join('、')}。刷新只会重读数据。请打开配套的新版观察面板，无需重启采集器。</p>`:'';
}

function home() {
  const r=state.run, demo=mode==='demo', worker=state.scout||{}, src=state.source||{}, actions=state.actions||{};
  const results=checks(), positive=results.filter(c=>c.status==='positive_conditional_quote'), valid=results.filter(c=>c.curve);
  const active=worker.enabled===true, busy=state.progress?.running===true, isExternal=state.deployment?.observer===true;
  const lastFailure=state.last_failure;
  const latest=src.last_success||r?.finished_at;
  const freshStage=src.progress_recent===true&&state.progress?.running===true;
  const issue=worker.error||r?.catalog_errors?.[0]||
    (lastFailure && (!latest || Date.parse(lastFailure.at)>=Date.parse(latest)) ? lastFailure.error : null);
  const label=demo?'合成演示':state.emergency_stop?'紧急停止':isExternal
    ? (src.watch_requested===false?'监测开关暂停':freshStage?'近期记录 · '+(state.progress.stage==='catalog'?'采集目录':'核验盘口'):
      src.stale===true?'未见近期成功轮次':src.stale===false?'近期有成功轮次':'采集状态未知')
    : busy?'单次扫描中':worker.pausing?'暂停中':active?'持续扫描已启用':actions.watch?'持续扫描已暂停':'采集状态未知';
  const stageLabels={initial_only:'初始快照 · 补价结果待确认',unconfirmed:'补价记录待核对',follow_partial:'补价观察不完整',follow_complete:'补价观察已结束'};
  const phase=demo?'':stageLabels[src.quote_stage]||'';
  const provisional=['initial_only','unconfirmed'].includes(src.quote_stage);
  const headline=demo?'演示工作区':!r?'等待已保存的扫描':provisional?'已读取初始快照，补价结果待核对':positive.length?'有达标报价快照':valid.length?'已核对报价，未发现达标组合':'当前快照的有效报价不足';
  const summary=demo?'合约、盘口和成交为合成样本。':!r?'数据源尚未提供可展示的已完成轮次。':
    '本轮有 '+displayCount(r.quote_attempts)+' 次报价尝试，'+displayCount(r.valid_quotes)+' 次可以定价，'+displayCount(r.positive_snapshot_quotes)+' 次达标。';
  const policy=isExternal?'只读镜像。持续扫描和单次市场扫描由原采集器管理。':
    actions.watch?'本机拥有扫描控制。手动扫描只采集公开行情，不模拟下单。':state.deployment?.read_only?'本服务为只读，扫描控制由服务所有者管理。':'后端未提供控制能力信息，扫描控制暂不可用。';
  const button = demo?'<button class="primary" id="tryExample">查看示例 '+right+'</button>':
    '<button class="primary" id="refreshSource">刷新研究数据</button>'+
    (actions.workbench?'<button class="link" id="openWorkbench">双腿研究台</button>':'')+
    (actions.scan && !active?'<button class="link" id="scan" '+(busy?'disabled':'')+'>扫描一次（只读行情）</button>':'')+
    (actions.watch?'<button class="link" id="watch" '+(worker.pausing?'disabled':'')+'>'+(active?'暂停持续扫描':'开始持续扫描')+'</button>':'')+
    '<button class="link" id="activity">运行详情 '+right+'</button>';
  $('#decision').innerHTML=`<div class="terminal panel">
    <div class="terminal-body"><div class="status"><i class="${src.stale||issue?'warn':active||busy?'on':''}"></i>${label}${!demo&&src.stale?' · 最近轮次已超过 5 分钟':''}</div>
    <h1>${headline}</h1><p>${summary}</p>${phase?'<small id="quoteStage">'+esc(phase)+(src.follow_finished_at?' · '+esc(stamp(src.follow_finished_at))+' 台北':'')+'</small>':''}<div class="actions">${button}</div><p id="sourceReadStatus" class="smallcopy read-status" role="status"></p>${demo?'':`<p class="smallcopy">${policy}</p>${observerCompatibility(state.deployment)}`}</div>
    <dl class="terminal-meta"><div><dt>初始快照 · 台北</dt><dd data-run="${esc(r?.id||'')}">${stamp(src.snapshot_at||r?.finished_at)}</dd></div>
    <div><dt>目录采集 · 台北</dt><dd>${stamp(src.catalog_at||r?.catalog_at)}</dd></div>
    <div><dt>结果发布时间 · 台北</dt><dd>${src.published_at?stamp(src.published_at):'未留存'}</dd></div>
    <div><dt>本轮可定价双腿 · 台北</dt><dd>${stamp(r?.latest_valid_pair_at)}</dd></div>
    ${demo?'':`<div><dt>最近盘口接收 · 台北</dt><dd id="bookReceiptAt">${src.book_receipt_at?stamp(src.book_receipt_at):'未知'}</dd></div>
    <div><dt>该批盘口交易所时间 · 台北</dt><dd id="bookExchangeAt">${src.book_exchange_at?stamp(src.book_exchange_at):'未知'}</dd></div>`}
    <div><dt>最近轮次距今</dt><dd>${demo?'固定演示':src.age_seconds==null?'未知':esc(duration(src.age_seconds))+(src.stale?' · 超过 5 分钟':'')}</dd></div>
    <div><dt>数据源</dt><dd>${demo?'独立演示库':isExternal?'广域采集库 · 只读':'本机研究库'}</dd></div>
    <div><dt>页面读取 · 台北</dt><dd id="readAt">${stamp(state.clientReadAt)}</dd></div></dl></div>`;
  const today=!demo && state.daily?.rounds>0;
  const dailyValue=value=>dailyRead&&!state.daily?'读取中':displayCount(today?value:null);
  $('#metrics').innerHTML=statTiles(demo?[
    ['示例合约',displayCount(r?.catalog_count)],['跨市场组合',displayCount(r?results.length:null)],
    ['可计算成本',displayCount(r?valid.length:null)],['达标快照',displayCount(r?positive.length:null)]
  ]:[
    ['首次取价',dailyValue(state.daily?.first)],['新增事件组',dailyValue(state.daily?.new_groups)],
    ['首轮可定价',dailyValue(state.daily?.request_quality?.first?.priced)],['达标合约对',dailyValue(state.daily?.positive)]
  ]);
  if(today){
    $('#metrics').insertAdjacentHTML('afterbegin',`<button id="dailyReport"><b>每日记录</b><span>趋势与历史日期 ${right}</span></button>`);
    $('#dailyReport').onclick=()=>showDay(state.daily);
  }
  readFeedback();
  if($('#refreshSource'))$('#refreshSource').onclick=()=>refresh(true);
  if($('#openWorkbench'))$('#openWorkbench').onclick=()=>openWorkbench();
  if($('#watch'))$('#watch').onclick=()=>watch(!active);
  if($('#scan'))$('#scan').onclick=scanOnce;
  if($('#activity'))$('#activity').onclick=activity;
  if($('#tryExample'))$('#tryExample').onclick=()=>openCase(results[0]);
  $('#workspace').innerHTML=`${demo?'':runMetrics(r,state.daily)}<div class="sectionhead"><div><h2>组合检查</h2><small>${demo?'固定演示':'最近一轮 · 保存快照'}</small></div>
    <div class="filters" id="pick"></div></div><div id="picks"></div>`;
  if(today && (state.daily.comparison||state.daily.cross_domain)){
    const wide=!!state.daily.comparison,b=state.daily.comparison||state.daily.cross_domain;
    $('#workspace').insertAdjacentHTML('beforeend',`<button id="bridgeReport"><b>AI 与确定性方法</b><span>${displayCount(wide?b.screened_events:b.events)} 个事件 · ${displayCount(wide?b.missed:b.nominated)} 条${wide?'额外':''}提名 ${right}</span></button>`);
    $('#bridgeReport').onclick=()=>showBridges(state.daily,wide);
  }
  if($('#coverageFunnel'))$('#coverageFunnel').onclick=openCoverage;
  if(isExternal&&!demo&&$('#coverageFunnel')){
    $('#coverageFunnel').insertAdjacentHTML('afterend','<div class="actions explorer-launch"><button class="link" id="marketExplorer">市场目录</button><button class="link" id="candidateExplorer">候选档案</button><button class="link" id="coverageLedger">目录与覆盖</button><button class="link" id="followReplay">补价回放</button></div>');
    $('#marketExplorer').onclick=()=>openResearchExplorer('markets');
    $('#candidateExplorer').onclick=()=>openResearchExplorer('candidates');
    $('#coverageLedger').onclick=openCoverageLedger;
    if(state.deployment?.domain_outcomes){
      $('#coverageLedger').insertAdjacentHTML('afterend','<button class="link" id="openDomainStudy">六领域选样对照</button>');
      $('#openDomainStudy').onclick=openDomainStudy;
    }
    if(state.deployment?.price_paths){
      $('#followReplay').insertAdjacentHTML('beforebegin','<button class="link" id="priceAttribution">事件首次有价</button>');
      $('#priceAttribution').onclick=()=>openPricePaths(state.daily?.date||new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Taipei'}).format(new Date()));
    }
    if(state.deployment?.review_window){
      $('#followReplay').insertAdjacentHTML('beforebegin','<button class="link" id="reviewLedger">审核去重</button>');
      $('#reviewLedger').onclick=openReviewWindow;
    }
    if(src.quote_stage!==undefined)$('#followReplay').onclick=()=>openFollow();
    else $('#followReplay').replaceWith(Object.assign(document.createElement('small'),{textContent:'此旧服务不支持补价回放与审核去重'}));
  }
  if(issue&&!demo) {
    const stampText=state.last_failure?.at ? stamp(state.last_failure.at)+' · ' : '';
    $('#workspace').insertAdjacentHTML('afterbegin',`<p class="notice">已记录异常 · ${esc(stampText+issue)}</p>`);
  }
  renderList();
}

function describe(c){
  const a=c.question_a||'',b=c.question_b||'', asset=a.match(/Bitcoin|Ethereum|Solana|XRP/i)?.[0]?.toLowerCase();
  const info={bitcoin:['₿','比特币','BTC'],ethereum:['♦','以太坊','ETH'],solana:['≋','Solana','SOL'],xrp:['X','瑞波币','XRP']}[asset];
  const price=x=>x.match(/\$[0-9,.]+/)?.[0];
  const family=c.review.measurement?.family||'';
  const spec=c.review.measurement||{},x=spec.threshold_a,y=spec.threshold_b;
  if(family==='stocks')return ['other','↗',spec.metric.replace(/ 1m .*/,''), (spec.operator==='>='?'12 月最高价':'12 月最低价')+' · 未触及 $'+x+'  +  触及 $'+y];
  if(family==='institutions'||family==='legislation')return ['other','↗',scopeTitles[c.a]||a,'买入 A 否 + B 是 · '+b];
  if(family==='government')return ['other','▤','美国政府 · 12 月停摆','少于 '+x+' 天  +  至少 '+y+' 天'];
  if(family==='energy')return ['other','◒','美国普通汽油 · '+(a.includes('week')?'12 月 14 日当周':'12 月'),(spec.operator==='>='?'最高价':'最低价')+' · 未触及 $'+x+'  +  触及 $'+y];
  if(family==='consumer')return ['other','$','美国碎牛肉 · 每磅零售价','未达到 $'+x+'  +  达到 $'+y];
  if(family==='science')return ['other','π','千禧年数学难题 · CMI 官方声明',a.match(/20\d\d/)?.[0]+' 年底前未公布  +  '+b.match(/20\d\d/)?.[0]+' 年底前公布'];
  if(family==='sports')return ['sport','∑',a.replace(/: O\/U .*$/,''),'全场总分 · 小于 '+x+'  +  大于 '+y];
  if(family==='rates')return ['cpi','%',a.match(/(\d+)-year/)?.[1]+' 年期美债收益率',spec.operator==='<'?'未跌破 '+x+'%  +  跌破 '+y+'%':'未达到 '+x+'%  +  达到 '+y+'%'];
  if(family==='earnings')return ['other','↗','Anthropic · '+(a.match(/Q[1-4]|2027/)?.[0]||'')+' 营收','不超过 $'+x+'B  +  超过 $'+y+'B'];
  if(family==='politics')return ['other','%','特朗普 · 民调支持率','未降至 '+x+'%  +  降至 '+y+'%'];
  if(family==='equities')return ['other','∿','标普 500 · '+(spec.operator==='<='?'最低点':'最高点'),'未触及 '+x+'  +  触及 '+y];
  if(family==='geopolitics')return ['other','◎','俄乌 · 达成停火协议',(a.split('by ')[1]||'未知时间').replace(/\?$/,'')+' 前未达成  +  '+(b.split('by ')[1]||'未知时间').replace(/\?$/,'')+' 前达成'];
  if(family.startsWith('Tomatometer:')){
    const m=c.review.measurement;
    return ['other','★',family.split(':').slice(2).join(':')+' · 影评人评分','低于 '+m.threshold_a+' 分  +  至少 '+m.threshold_b+' 分'];
  }
  if(info&&price(a)&&price(b)&&family.includes('_low_'))
    return [asset,info[0],info[1]+' · 12 月最低价','高于 '+price(a)+'  +  不高于 '+price(b)];
  if(info&&price(a)&&price(b)&&family.includes('_close_')){
    const day=family.split('_close_')[1].slice(5,10).replace('-',' 月 ');
    return [asset,info[0],info[1]+' · '+day+' 日美东午间收盘','不高于 '+price(a)+'  +  高于 '+price(b)];
  }
  if(info&&price(a)&&price(b)&&a.includes('reach')&&b.includes('reach')) {
    const window=a.includes('in December')?'12 月':a.includes('2026')?'2026 年底前':'';
    return [asset,info[0],info[1]+' · '+window+'触价','未触及 '+price(a)+'  +  触及 '+price(b)];
  }
  if(c.review.measurement?.family==='BLS_CPI_2026')return ['cpi','%','美国通胀 · 2026 年','不超过 '+a.match(/[\d.]+%/)[0]+'  +  超过 '+b.match(/[\d.]+%/)[0]];
  if(c.review.measurement?.family==='GTA_VI_Windows_release') return ['release','VI','GTA VI · 电脑版发行','3 月底前未发行  +  6 月底前发行'];
  return ['other','↗',a,b];
}
function renderList(){
  const all=checks(), rows=all.filter(c=>listFilter==='all'||(listFilter==='events'?c.first_group===true:listFilter==='new'?c.first_quote===true:listFilter==='repeat'?c.first_quote===false:!!c.curve));
  $('#pick').innerHTML=[['all','全部'],['events','新事件'],['new','首次'],['repeat','跟踪'],['priced','有报价']].map(([key,title])=>
    '<button data-pick="'+key+'" class="'+(key===listFilter?'active':'')+'">'+title+'</button>').join('');
  document.querySelectorAll('[data-pick]').forEach(b=>b.onclick=()=>{listFilter=b.dataset.pick;listLimit=6;renderList()});
  const html=rows.slice(0,listLimit).map((c,i)=>{
    const [type,symbol,title,legs]=describe(c), q=c.curve?.best, why=c.quote_error||'',
      pass=c.status==='positive_conditional_quote',
      reason=q?pass?'正收益快照':n(q.spend)>n(q.conditional_payout_floor)?'含费成本过高':'预留后未达标':why==='stale_book'?'报价过旧':why==='asynchronous_books'?'报价不同步':reasonText(why)[0];
    return `<button class="pick" data-case="${i}"><span class="coin ${type}">${symbol}</span>
      <span class="pair"><b>${esc(title)}</b><small>${esc(legs)}</small></span>
      <span class="source">${c.first_quote==null?'':c.stream_tick?'同步补价':c.first_group?'新事件':c.first_quote?'首次取价':'再次跟踪'}</span>
      <span class="outcome ${q?pass?'positive':'negative':''}">${q?money(q.net_floor):''}<small>${esc(reason)}</small></span>${right}</button>`;
  }).join('');
  $('#picks').innerHTML=(html?'<div class="picks">'+html+'</div>':emptyPanel(all.length?'这个分类暂无组合':'等待跨市场报价',all.length?'试试其他分类。':'有结果后会在这里列出每一对的成本与原因。'))+
    (rows.length>listLimit?'<button class="more">显示更多 · 还有 '+(rows.length-listLimit)+' 对</button>':'');
  document.querySelectorAll('[data-case]').forEach(b=>b.onclick=()=>openCase(rows[+b.dataset.case]));
  if($('.more')) $('.more').onclick=()=>{listLimit+=10;renderList()};
}
function sheet(html){
  $('#sheetBody').innerHTML=html;
  if(!$('#sheet').open) $('#sheet').showModal();
  $('#sheet').scrollTop=0;
}
let caseRequest=0;
function followStatus(code){
  const labels={stale_book:'盘口过旧',asynchronous_books:'双腿不同步',waiting_for_depth:'等待双腿盘口',
    empty_ask_book:'没有卖盘',no_positive_size:'可定价，未达标',positive_conditional_quote:'有条件达标快照',
    stale_metadata:'规则记录过期',request_latency_exceeded:'请求耗时超限',quote_blocked:'未能定价',
    'no_feasible_size:':'无合规规模，未列明细','no_feasible_size:below_minimum_cash':'金额未达起订要求',
    'no_feasible_size:below_minimum_cash,over_budget':'最低金额与预算冲突'};
  return labels[code]||code||'未知';
}
function followTone(code){
  if(['no_positive_size','positive_conditional_quote'].includes(code))return 'priced';
  if(code==='stale_book')return 'old';
  if(code==='asynchronous_books')return 'apart';
  return 'other';
}
function showSizeBarriers(out,records,observed,r){
  const blocked=observed.filter(e=>e.diagnosis.stage==='synchronized_unpriced');
  if(!blocked.length)return;
  const host=out.querySelector('#sizeBarriers');
  host.textContent='首次同步后的订单限制未知，缺少匹配的原始依据。';
  if(!Array.isArray(records)||records.length!==blocked.length)return;
  const links=[];
  for(const e of blocked){
    const matches=records.filter(x=>x.id===e.id);
    if(matches.length!==1||matches[0].tick!==e.diagnosis.synchronized_ticks[0])return;
    const x=matches[0];
    const link=`<button class="link" data-size-pair="${r.entries.indexOf(e)}" data-size-tick="${x.tick}">${esc(e.a)} → ${esc(e.b)} · 第 ${x.tick} 次</button>`;
    if(x.state!=='arithmetic_matched'||e.observations[x.tick-1]!==x.original){
      links.push(`<p>${link} · 无法从留存证据复算</p>`);continue;
    }
    const leg=i=>i===0?'NO(A)':'YES(B)';
    const why=()=>{
      if(x.cause==='empty')return x.depth.flatMap((v,i)=>Number(v)===0?[leg(i)+' 无可用卖盘']:[]).join('、');
      if(x.cause==='dust')return '可用量低于份额步长';
      if(x.cause==='shares')return '至少需配对 '+esc(x.minimum_shares)+' 份';
      if(x.cause==='budget')return `同时达到两腿最低订单需要 ${esc(x.min_order)} 份，含费用与预留共需 $${esc(x.capital)}，上限 $${esc(x.budget)}`;
      if(x.cause==='cash')return x.shortfall.flatMap((v,i)=>Number(v)>0?[
        `${leg(i)} 买到上限仅 $${esc(x.cash_at_cap[i])}，距最低 $${esc(x.minimum_cash[i])} 还差 $${esc(v)}`]:[]).join('、');
      return '原因未知';
    };
    links.push(`<p>${link}<br>同量上限 ${esc(x.quantity_cap)} 份 · ${why()}</p>
      <small>NO(A) 卖量 ${esc(x.depth[0])}，YES(B) 卖量 ${esc(x.depth[1])}，研究上限 ${esc(x.max_shares)} 份。
      ${x.ask_sum==null?'缺少两腿卖价。':'最低卖价之和 $'+esc(x.ask_sum)+' / 对，未扣费。'}</small>`);
  }
  host.innerHTML=`<details id="blockedOrders"><summary>已同步仍未定价 · 展开 ${links.length} 对的订单限制</summary>
    <p>仅核对各对首次同步时的历史卖盘。按原研究口径同时要求份额和金额达标，未确认交易所会接受订单。点击编号可查看原始检查。</p>
    ${links.join('')}</details>`;
  host.querySelectorAll('[data-size-pair]').forEach(b=>b.onclick=()=>{
    const picker=$('#followPick');
    picker.value=b.dataset.sizePair;picker.onchange();
    $('#followPair').querySelectorAll('.follow-strip button')[Number(b.dataset.sizeTick)-1].click();
    $('#followSample').scrollIntoView({block:'center'});
  });
}

function betweenTicks(out,data,r,observed){
  const box=out.querySelector('#betweenTicks');
  if(!data||data.state!=='matched'){
    box.textContent='检查间隔回放未知 · 缺少连续、可核对的双腿记录。';
    return;
  }
  const x=data;
  const matched=x.rows.filter(row=>row.checks.length);
  const measured=x.rows.flatMap(row=>row.checks);
  const prior=matched.filter(row=>row.checks.some(c=>c[1]));
  const early=matched.filter(row=>row.checks.some(c=>c[2]));
  if(x.delay_ms!==100||x.possible!==29*observed.length||x.intervals!==measured.length||
     x.matched_requests!==matched.length||x.periodic_requests!==prior.length||x.earlier_requests!==early.length||
     x.rows.length!==observed.length||new Set(x.rows.map(row=>row.id)).size!==observed.length||
     x.added_requests!==early.filter(row=>!prior.includes(row)).length||x.lost_requests!==prior.filter(row=>!early.includes(row)).length||
     x.periodic!==measured.filter(c=>c[1]).length||x.earlier!==measured.filter(c=>c[2]).length||
     x.wins!==measured.filter(c=>!c[1]&&c[2]).length||x.losses!==measured.filter(c=>c[1]&&!c[2]).length||
     x.advanced!==measured.filter(c=>c[4]).length||x.triggered!==measured.filter(c=>c[3]).length||
     Object.values(x.excluded).reduce((a,b)=>a+b,0)+x.intervals!==x.possible)throw Error('interval_mismatch');
  const links=[];
  for(const row of x.rows){
    const entry=observed.find(e=>e.id===row.id);
    const seen=new Set();
    if(!entry)throw Error('unknown_pair');
    for(const [tick,endpoint,alternative,fired,moved] of row.checks){
      if(!Number.isInteger(tick)||tick<2||tick>30||seen.has(tick)||
         ![endpoint,alternative,fired,moved].every(b=>typeof b==='boolean')||
         (moved&&!fired)||(!moved&&endpoint!==alternative)||
         entry.diagnosis.synchronized_ticks.includes(tick)!==endpoint)throw Error('interval_endpoint_changed');
      seen.add(tick);
      if(endpoint===alternative)continue;
      links.push(`<p><button class="link" data-interval-pair="${r.entries.indexOf(entry)}" data-endpoint="${tick}">${alternative?'新增':'漏掉'} · 第 ${tick-1}–${tick} 次 · ${esc(entry.a)} → ${esc(entry.b)}</button></p>`);
    }
  }
  box.innerHTML=`<h3>提前检查，能覆盖更多请求吗？</h3>
    <div class="follow-stats">
     <div><small>原时点通过时效</small><strong id="periodicHits">${x.periodic_requests} / ${matched.length}</strong></div>
     <div><small>改用推送触发</small><strong id="earlyHits">${x.earlier_requests} / ${matched.length}</strong></div>
     <div><small>新增 / 漏掉请求</small><strong>+${x.added_requests} / −${x.lost_requests}</strong></div>
    </div>
    <p>同一请求的多个通过时点只计一次。可比区间 ${x.intervals} / ${x.possible}，合计 ${x.advanced} 次提前。按区间计通过次数从 ${x.periodic} 到 ${x.earlier}，新增 ${x.wins} 次、漏掉 ${x.losses} 次。</p>
    <small>只核对两条腿的时效。首次同步推送后等待 100 毫秒，再检查当时的盘口。最迟在原时点检查。每个可比区间仍只做一次最终判断，监听和筛选消息会增加计算量。没有重新定价。</small>
    <details id="intervalExamples"><summary>查看差异与排除原因</summary>
      <p>无可比区间的请求 ${observed.length-matched.length} 个。缺少两端时钟或引用不符 ${x.excluded.missing_or_unmatched_endpoint||0} 个区间，连接或采样中断 ${x.possible-x.intervals-(x.excluded.missing_or_unmatched_endpoint||0)} 个。</p>
      ${links.length?'点选后查看右端点的原始记录。'+links.join(''):'可比区间内无变化。'}</details>`;
  box.querySelectorAll('[data-interval-pair]').forEach(link=>link.onclick=()=>{
    const picker=$('#followPick');
    picker.value=link.dataset.intervalPair;picker.onchange();
    $('#followPair').querySelectorAll('.follow-strip button')[Number(link.dataset.endpoint)-1].click();
    $('#followSample').scrollIntoView({block:'center'});
  });
}

function followClocks(body,r,observed){
  const button=body.querySelector('#readFollowClock');
  if(!button)return;
  const out=body.querySelector('#followClock');
  button.onclick=async()=>{
    if(button.disabled)return;
    button.disabled=true;
    out.textContent='正在核对原始盘口时间…';
    out.dataset.state='reading';
    try{
      const query=new URLSearchParams({mode:'live',round:r.id,pin:r.clock_pin});
      const d=await api('/api/research/follow?'+query);
      if(!out.isConnected)return;
      if(d.run!==r.id||d.pin!==r.clock_pin)throw Error('wrong_clock_round');
      if(d.state==='unknown'){
        out.dataset.state='unknown';
        out.textContent=d.reason==='round_changed'?'本轮版本已变化，请重开补价回放。':
          '原始推送已轮换、缺失或无法与这轮记录核对。时间原因未知。';
        return;
      }
      const keys=['old_on_receipt','aged_after_receipt','exchange_only','arrival_only','both','within_limits'];
      const counts=keys.map(k=>d.counts?.[k]??0);
      const [old,wait,market,local,both,ok]=counts;
      const unique=keys.map(k=>d.first_pair_reference?.[k]??0);
      const different=unique.reduce((a,b)=>a+b,0);
      if(d.state!=='matched'||!d.counts||!d.first_pair_reference||d.at!==r.at||d.requests!==observed.length||
         unique.some((x,i)=>x>counts[i])||d.leg_old>d.distinct_leg_refs||d.distinct_leg_refs>2*different||
         ![d.without_clock,...counts,...unique,d.distinct_leg_refs,d.leg_old].every(x=>Number.isInteger(x)&&x>=0)||
         counts.reduce((a,b)=>a+b,d.without_clock)!==30*d.requests||
         ok!==observed.reduce((sum,e)=>sum+e.diagnosis.synchronized_ticks.length,0))
        throw Error('clock_count_mismatch');
      out.dataset.state='matched';
      out.innerHTML=`<b>原始推送复算 · ${d.requests} 对 × 30 次</b>
        <p>过旧 ${old+wait} 次。至少一腿收到时已超 ${number(d.max_age)} 秒的有 <b>${old}</b> 次，收到后才超龄的有 <b>${wait}</b> 次。</p>
        <p>未过旧但不同步 ${market+local+both} 次。仅交易所时差超 ${number(d.max_skew)} 秒 ${market} 次，仅本机接收差超限 ${local} 次，两者均超限 ${both} 次。</p>
        <p id="distinctClocks">${different?`相同双腿引用只看首次，共 ${different} 组，其中 ${unique[0]+unique[1]} 组过旧。按单腿记录去重，${d.distinct_leg_refs} 份中有 ${d.leg_old} 份收到时已旧。`:'没有可核对的双腿引用。'}</p>
        <small>通过时效检查 ${ok} 次，未核对双腿时钟 ${d.without_clock} 次。一次检查可重复读到同一笔更新。交易所时间较早不代表网络传输慢。</small>
        <section id="betweenTicks" class="researchnote"></section><section id="sizeBarriers"></section>`;
      betweenTicks(out,d.between,r,observed);
      showSizeBarriers(out,d.barriers,observed,r);
    }catch{
      if(out.isConnected){
        out.dataset.state='error';
        out.textContent='时间证据读取失败或与当前轮次不符。请稍后重试。';
      }
    }finally{
      button.disabled=false;
    }
  };
}

function followBarriers(observed){
  if(!observed.length)return '';
  if(!observed.every(e=>e.diagnosis))return '<p>未留存足够的双腿检查信息，后续受阻原因未知。</p>';
  const aligned=observed.filter(x=>x.diagnosis.stage==='synchronized_unpriced');
  const apart=observed.filter(x=>x.diagnosis.stage==='no_sync');
  return `<div class="follow-barriers" id="followBarriers">
    <span>仍未定价</span>
    ${[['synchronized_unpriced','曾同步',aligned],['no_sync','未见同步',apart]].map(([key,label,rows])=>
      `<button type="button" data-blocked-stage="${key}" ${rows.length?'':'disabled'}>${label} · ${rows.length}</button>`).join('')}
    <small>点击逐条查看</small>
  </div>`;
}

function followDiagnosis(d){
  if(!d)return '';
  const {synchronized_ticks:ticks,after_sync:failures,changes,comparable}=d;
  const title={priced:'后来可定价',no_sync:'30 次检查中未见双腿同步',synchronized_unpriced:'曾经同步，仍未定价'}[d.stage];
  const activity=changes?`在 ${comparable} 段可比的相邻记录中，A 否的盘口引用变化 ${changes[0]} 次，B 是变化 ${changes[1]} 次。`:'没有可比较的连续双腿记录，无法判断更新。';
  return `<div id="followBarrier" data-stage="${esc(d.stage)}">
    <b>${esc(title)}</b> · 同步 ${ticks.length} / 30 次
    ${Object.entries(failures).map(([k,count])=>`<span>${esc(followStatus(k))} · ${count} 次</span>`).join('')}
    <small>${activity}只比较同一连接下的记录，引用变化不代表价格变化。检查间隔内的情况未知。</small></div>`;
}

function followCalculator(box,r,e){
  const cost=e.cost;
  if(!state.deployment?.cost_receipts||!state.actions.workbench||!cost?.receipt_pin||cost.state!=='cost_matched')return;
  box.querySelector('.follow-cost').insertAdjacentHTML('beforeend',`
    <form id="followSize">
      <label for="followShares">按第 ${number(cost.tick)} 次卖盘试算</label>
      <input id="followShares" inputmode="decimal" maxlength="21" required value="${esc(cost.quantity)}" aria-label="历史试算份额">
      <button type="submit">复算成本</button>
      <button type="button" class="link" id="saveFollow">保存单笔证据</button>
    </form><output id="followAnswer" role="status"></output>
    <div id="followLimits" hidden>
      <strong></strong>
      <div><button class="link" type="button" data-bound="first">试算下限</button><span></span></div>
      <div><button class="link" type="button" data-bound="last">试算上限</button><span></span></div>
    </div>
    <output id="followDownload" role="status"></output>
    <small>只用原时点的盘口。文件保存原份额和双腿依据，不含账户。仅供本地复核。</small>`);
  const form=box.querySelector('#followSize'),input=form.querySelector('input');
  const answer=box.querySelector('#followAnswer'),save=form.querySelector('#saveFollow');
  const explanations={below_minimum_cash:'未达到单腿最低金额',below_minimum_shares:'未达到最低份额',
    over_budget:'超出当时的资金上限',above_share_limit:'超出当时的份额上限',
    insufficient_ask_depth:'卖盘深度不足',invalid_share_precision_or_quantity:'份额不符合当时精度'};
  const range=box.querySelector('#followLimits');
  const buttons=[...range.querySelectorAll('button')];
  let busy=false,limits=null;
  for(const btn of buttons)btn.onclick=()=>{
    if(!busy&&limits){input.value=limits[btn.dataset.bound];read(false);}
  };
  input.oninput=()=>{answer.textContent='';};
  async function read(download){
    if(busy)return;
    const amount=input.value.trim();
    if(!download&&!/^\d{1,12}(?:\.\d{1,8})?$/.test(amount)){
      answer.textContent='请输入正数，最多八位小数。';return;
    }
    const params=new URLSearchParams({mode:'live',round:r.id,candidate:e.id,pin:cost.receipt_pin});
    if(!download)params.set('quantity',amount);
    busy=true;
    for(const control of [...form.elements,...buttons])control.disabled=true;
    const saved=box.querySelector('#followDownload');
    if(!download)saved.textContent='';
    const message=download?saved:answer;
    message.textContent='正在按原记录复核…';
    try{
      const x=await api('/api/research/follow-cost?'+params);
      if(!form.isConnected||!$('#sheet').open||mode!=='live')return;
      if(x.pin!==cost.receipt_pin)throw Error('saved_price_changed');
      if(download){
        const doc=JSON.parse(x.file);
        if(doc.body.run!==r.id||doc.body.candidate.id!==e.id||doc.body.tick.number!==cost.tick)
          throw Error('saved_price_changed');
        const a=document.createElement('a');
        const url=URL.createObjectURL(new Blob([x.file],{type:'application/json'}));
        a.href=url;
        a.download='orbit-cost-'+r.id+'-'+e.id+'.json';
        document.body.append(a);a.click();a.remove();
        setTimeout(()=>URL.revokeObjectURL(url),30000);
        saved.textContent='已请求下载原始份额证据。可用 scripts/replay_saved_quote.py 离线复算。';
      }else{
        const v=x.result;
        if(v.run!==r.id||v.a!==e.a||v.b!==e.b||v.tick!==cost.tick||v.spend!==cost.spend)
          throw Error('saved_price_changed');
        limits=v.limits;
        range.querySelector('strong').textContent='历史可试算 '+limits.first+'–'+limits.last+' 组 · 每档 '+limits.step;
        for(const btn of buttons){
          const low=btn.dataset.bound==='first',why=low?limits.lower:limits.upper;
          btn.nextElementSibling.textContent=(low?'少一档':'多一档')+' · '+(explanations[why]||why);
        }
        range.hidden=false;
        const q=v.alternative;
        answer.textContent=q.reason?amount+' 组 · '+(explanations[q.reason]||q.reason):
          q.quantity+' 组 · 含费支出 $'+q.spend+' · 其中 A 费用 $'+q.fees_a+'，B 费用 $'+q.fees_b+' · 另预留 $'+q.buffer+' · 资金占用 $'+q.capital;
      }
    }catch(err){
      range.hidden=true;
      limits=null;
      if(form.isConnected){saved.textContent='';answer.textContent=actionMessage(err);}
    }finally{
      busy=false;
      for(const control of [...form.elements,...buttons])control.disabled=false;
    }
  }
  form.onsubmit=event=>{event.preventDefault();read(false);};
  save.onclick=()=>read(true);
}

function savedFollowCost(x){
  if(!x)return '';
  if(x.state!=='cost_matched'){
    const reason=({missing_saved_books:'缺少原始卖盘或版本不符',recomputed_cost_mismatch:'复算金额与留存结果不符',
      decision_config_mismatch:'该轮配置与留存版本不符',decision_link_mismatch:'决策时点或双腿引用不匹配',
      decision_market_mismatch:'决策引用的市场快照缺失或版本不符',
      book_tick_mismatch:'盘口与推送记录不一致',missing_constraint_sources:'缺少原始订单约束'})[x.reason];
    return '<p>留存成本无法复核 · '+esc(reason||x.reason||'缺少证据')+'</p>';
  }
  const source=({decision:'按决策引用的两份市场快照复算',legacy_round:'使用旧版整轮市场表，未留存逐笔市场快照'})[x.metadata_source]||'当前服务未报告市场快照来源';
  const rule=x.metadata_source==='decision'&&x.certificate==='bound'?'证书与历史规则复算相符':'缺少有效规则证书';
  const notices=x.metadata_source==='decision'&&x.clarifications==='checked_empty'?'已核查无澄清':'澄清核查未通过或缺证';
  return `<div class="follow-cost"><b>第 ${number(x.tick)} 次 · 历史成本复算相符</b>
    <p>${esc(x.quantity)} 组 · 含费支出 $${esc(x.spend)} · 另预留 $${esc(x.buffer)}</p>
    <details><summary>查看两腿金额与费用</summary>
      <p>A 否 · $${esc(x.a)} ＋ 手续费 $${esc(x.fee_a)}<br>B 是 · $${esc(x.b)} ＋ 手续费 $${esc(x.fee_b)}</p>
      <small>使用归档时的两份推送卖盘、订单约束和指定份额。${x.conditions_recorded?'':'旧档未单独留存定价条件清单。'}仅核算已保存的一次补价。</small>
    </details><small class="follow-source">${esc(source)}。</small><br><small>${esc(rule)} · ${esc(notices)}。未据此确认可交易或盈利。</small></div>`;
}
function priorCoverage(r,e){
  const h=r.history,p=e.prior;
  if(!p||h?.state!=='recorded')return '<small id="priorPair">无法核对本轮前的留存记录，既往定价未知。</small>';
  const family=p.group_priced==null?'事件组未知':p.group_priced?'同组已有定价':'同组未见定价';
  const pair=p.priced?'此组合已有定价':p.attempts?'此前只见受阻请求':'此前未见此组合';
  return `<details id="priorPair"><summary>${pair} · ${family}</summary>
    <p>本轮前，对这两份合约共取价 ${number(p.attempts)} 次，曾可定价 ${number(p.priced)} 次，其中本日 ${number(p.today)} 次。${p.last_price?'最近有价轮次 '+esc(stamp(p.last_price))+'。':''}</p>
    <small>台北 ${esc(stamp(h.earliest))} 至 ${esc(stamp(h.through))} · ${number(h.rounds)} 轮。只查当天和前三天中本轮开始前已写入的轮次，按无向合约对和采集器的事件组标签统计。留存空档、规则变化和更早历史未核查。</small></details>`;
}

function followAllocation(r){
  const s=r.selection;
  if(!s)return '';
  const latency=r.requests-s.latency_unknown;
  const stats=s.known?`<p>原始盘口时间可核对 ${s.known} / ${r.requests}。发出前已旧 ${s.stale}，交易所时差超限 ${s.exchange}，两者重合 ${s.stale_and_exchange}。两腿到达时差超限 ${s.arrival}。请求耗时超限 ${latency?s.slow+' / '+latency:'未知'}。</p>
    <small>${s.intervals==null?'无法核对同批收发时间。':s.shared_pairs+' 对的两腿同批返回，共 '+s.intervals+' 组不同收发时间。相同时间只算一组，不能据此确定实际请求数。'}</small>`
    :'<p>原始盘口时钟无法核对。排序依据未知。</p>';
  const arm=(key,label)=>{
    const rows=s[key].map(i=>r.entries[i]);
    const quotes=rows.filter(x=>x.priced_ticks?.length);
    const hits=quotes.length;
    const costs=quotes.filter(x=>x.cost?.state==='cost_matched');
    const bound=costs.filter(x=>x.cost.metadata_source==='decision'&&x.cost.certificate==='bound'&&x.cost.clarifications==='checked_empty');
    return `<div><b>${label} · 可定价 <span data-arm="${key}">${hits} / ${rows.length}</span></b>
      ${hits?`<div><small data-evidence="${key}">成本相符 ${costs.length} · 同时有证书和澄清核验 ${bound.length}</small></div>`:''}
      <div>${s[key].map((i,j)=>{
        const e=rows[j],age=e.clock?e.clock.age.toFixed(2)+' 秒':'年龄未知';
        return `<button class="link" data-follow-row="${i}">${esc(e.a)} → ${esc(e.b)} · ${age} · ${e.priced_ticks?.length?'有价':'未见'}</button>`;
      }).join('')}</div></div>`;
  };
  const canCompare=s.eligible>0&&s.clock_missing<s.eligible;
  return `<details id="followAllocation"><summary>初始盘口与补价选样 · ${canCompare?'每组 '+s.ordered.length+' 对':'对照未知'}</summary>
    ${stats}${canCompare?`<p>只比较已跟踪的 ${s.eligible} 次时效受阻请求。按原记录顺序或两腿收齐时较旧一腿的年龄选至多 4 对。年龄未知 ${s.clock_missing} 对，排在末尾。点击任一组合查看原观察。</p>
      <div class="follow-options">${arm('ordered','原顺序')}${arm('freshest','较新优先')}</div>
      <small>按原始 30 次记录计数，曾可定价即计一次。成本相符仅指已保存的补价计算。两组可重叠，不能推算实际收益或网络成本。</small>`:''}</details>`;
}

async function openFollow(target=null){
  if(mode!=='live'||!state.deployment.observer)return;
  sheet('<small>广域采集器 · 历史数据</small><h2>补价回放</h2><div id="followWindow" aria-live="polite">正在核对最近 8 轮记录…</div>');
  const host=$('#followWindow');
  let data;
  try{data=await api('/api/research/follow?mode=live');}
  catch(error){
    if(!host.isConnected)return;
    host.innerHTML='<p>回放未读到数据 · '+esc(actionMessage(error))+'</p><button class="link">重试</button>';
    host.querySelector('button').onclick=()=>openFollow(target);
    return;
  }
  if(!host.isConnected||mode!=='live'||!$('#sheet').open)return;
  let pinned;
  if(target){
    const w=target.link;
    const matches=(data?.rounds||[]).filter(r=>r.id===w.run&&r.at===w.at&&r.state==='recorded');
    const exact=matches.length===1?matches[0].entries.filter(e=>e.a===w.a&&e.b===w.b&&e.group===w.group&&
      e.initial===w.reason&&e.priced_ticks?.length):[];
    if(exact.length!==1){
      host.innerHTML='<p id="followMissing">该轮可能已滚出最近 8 轮，或原方向与留存证据无法核对。未替换为其他组合。</p><button class="link">重新读取事件组</button>';
      host.querySelector('button').onclick=()=>openPricePaths(target.date);
      return;
    }
    pinned=exact[0];
  }
  if(!data?.rounds?.length){host.textContent='尚无已归档轮次。没有记录时无法估算补价效果。';return;}
  const stampTime=(at)=>stamp(at).split(' ').pop();
  host.innerHTML=`<div class="reporthead"><label>初始快照 · 台北 <select id="followRound">
    ${data.rounds.map((r,i)=>`<option value="${i}">${esc(stamp(r.at))}${r.state!=='recorded'?' · 缺证':''}</option>`).join('')}
    </select></label><small id="followCoverage"></small></div><div id="followBody"></div>`;
  function chooseRound(){
    const r=data.rounds[Number($('#followRound').value)];
    const body=$('#followBody');
    host.dataset.run=r.id;
    $('#followCoverage').textContent=r.state==='recorded'?'连接有效 '+r.covered.toFixed(1)+' / 60 秒':'';
    if(r.state!=='recorded'){
      body.innerHTML='<p>本轮逐次记录不完整或无法核对，补价效果未知。可选择其他轮次。</p><small>'+esc(r.reason)+'</small>';
      return;
    }
    const timing=r.entries.filter(e=>['stale_book','asynchronous_books'].includes(e.initial));
    const observed=timing.filter(e=>e.observations);
    const priced=observed.filter(e=>e.priced_ticks.length);
    const hits=name=>priced.filter(e=>e.priced_ticks.some(k=>data.windows[name].includes(k))).length;
    const start=(r.entries.includes(pinned)&&pinned)||priced[0]||observed[0]||r.entries[0];
    body.innerHTML=`<div class="follow-summary"><b>${timing.length} 次</b>初始报价过旧或不同步 · 本轮共 ${r.requests} 次请求</div>
      ${observed.length?`<div class="follow-stats">
        <div><small>前段 4 次</small><strong id="hitsEarly">${hits('early')} / ${observed.length}</strong></div>
        <div><small>分散 4 次</small><strong id="hitsSpread">${hits('spread')} / ${observed.length}</strong></div>
        <div><small>全部 30 次</small><strong id="hitsFull">${priced.length} / ${observed.length}</strong></div></div>
        <p class="smallcopy">对同一批受阻请求，数一数有多少曾经可以定价。前段查第 2、3、4、5 次，分散查第 2、10、20、30 次，后者等待更久。</p>`:''}
      ${timing.length>observed.length?`<p>另有 ${timing.length-observed.length} 次未留存对应观察，结果未知。</p>`:''}
      ${followBarriers(observed)}
      ${observed.length&&r.clock_pin&&state.deployment?.follow_clocks?
        '<button class="link" id="readFollowClock">复算这轮过旧与不同步的原因</button><div id="followClock" role="status"></div>':''}
      ${followAllocation(r)}
      ${start?`<label>选择组合<select id="followPick">${r.entries.map((e,i)=>`<option value="${i}">${esc(e.a)} → ${esc(e.b)} · ${esc(followStatus(e.initial))}${e.priced_ticks?.length?' · 有定价':''}</option>`).join('')}</select></label>
        <div id="followPair"></div>`:'本轮没有可查看的请求。'}
      <small>来源 ${esc(r.id)} · 观察结束 ${esc(stampTime(r.ended))}。颜色表示原采集器的历史判断，未逐次复算，也不代表当前报价或成交。</small>`;
    if(!start)return;
    followClocks(body,r,observed);
    const pick=$('#followPick');
    function choosePair(){
      const e=r.entries[Number(pick.value)], box=$('#followPair');
      const label=k=>'第 '+(k+1)+' 次 · '+r.elapsed[k].toFixed(2)+' 秒 · '+followStatus(e.observations[k]);
      const first=e.priced_ticks?.[0];
      const original=target?.first;
      box.innerHTML=`${pinned===e?`<p id="followOrigin">首次样本 · NO(${esc(original.a)}) + YES(${esc(original.b)}) · ${stamp(original.at)}<br>本次补价 · ${stamp(r.at)} · ${target.link.same_direction?'相同双腿与方向':'仅同组，市场对或方向不同'}。不能据此补全首次样本。</p>`:''}<p><b>A</b> ${esc(e.question_a||e.a)}<br><b>B</b> ${esc(e.question_b||e.b)}</p>
        ${priorCoverage(r,e)}
        ${e.clock?`<p id="followRestAge">初始收齐时最大年龄 ${e.clock.age.toFixed(2)} 秒 · ${e.clock.stale?'发送前已旧':'发送前未超龄'} · ${e.clock.exchange?'交易所时差超限':'交易所时差未超限'}</p>`:e.clock===null?'<p>初始盘口时间未知</p>':''}
        <b>初始 · ${esc(followStatus(e.initial))}</b>
        ${!e.observations?'<p>未找到这对合约的推送记录，后续状态未知。</p>':`
          <p>${first?'推送观察开始后 '+r.elapsed[first-1].toFixed(2)+' 秒首次可定价。':'这 30 次记录中未见可定价状态。'}</p>
          ${followDiagnosis(e.diagnosis)}
          <div class="follow-key">${[['priced','可定价'],['old','过旧'],['apart','不同步'],['other','其他']].map(([cls,name])=>`<span class="${cls}">${name}</span>`).join('')}</div>
          <div class="follow-strip" aria-label="逐次查看盘口状态">${e.observations.map((code,k)=>`<button class="${followTone(code)}" aria-label="${esc(label(k))}" title="${esc(label(k))}">${k+1}</button>`).join('')}</div>
          <output id="followSample"></output>`}
        ${savedFollowCost(e.cost)}
        ${state.actions.workbench?'<button class="link" id="followTransfer">带入双腿研究台 '+right+'</button>':''}`;
      followCalculator(box,r,e);
      const buttons=[...box.querySelectorAll('.follow-strip button')];
      buttons.forEach((node,k)=>node.onclick=()=>{
        buttons.forEach(item=>item.setAttribute('aria-pressed',String(node===item)));
        $('#followSample').textContent=label(k);
      });
      const selected=first||e.diagnosis?.synchronized_ticks[0]||1;
      buttons[selected-1]?.click();
      if($('#followTransfer'))$('#followTransfer').onclick=()=>{
        for(const side of ['a','b'])benchMarketNames.set(e[side],e['question_'+side]||'');
        openWorkbench(e.a,e.b);
      };
    }
    body.querySelectorAll('[data-blocked-stage]').forEach(node=>node.onclick=()=>{
      const indices=r.entries.flatMap((entry,i)=>entry.diagnosis?.stage===node.dataset.blockedStage?[i]:[]);
      if(!indices.length)return;
      pick.value=String(indices[(indices.indexOf(Number(pick.value))+1)%indices.length]);
      choosePair();
      $('#followBarrier')?.scrollIntoView({block:'center'});
    });
    body.querySelectorAll('[data-follow-row]').forEach(node=>node.onclick=()=>{
      pick.value=node.dataset.followRow;choosePair();pick.focus();
      pick.scrollIntoView({block:'center'});
    });
    pick.value=String(r.entries.indexOf(start));pick.onchange=choosePair;choosePair();
  }
  if(target)$('#followRound').value=String(data.rounds.findIndex(r=>r.id===target.link.run));
  $('#followRound').onchange=chooseRound;chooseRound();
  if(target)$('#followOrigin')?.scrollIntoView({block:'center'});
}

function quoteTimingExplanation(t){
  if(!t?.age_stage)return '<p>缺少可复核的原始双腿时间，无法定位阻塞阶段。</p>';
  const age={before_request:'请求发出时已有过期盘口',during_request:'发送到接收之间越过年龄上限',
    waiting_for_pair:'等待另一腿时越过年龄上限',within_at_pair:'两腿收齐时仍在年龄上限内'};
  const skew={exchange_only:'只有交易所时间差超限',receipt_only:'只有本地接收时间差超限',
    both:'两种时间差均超限',neither:'两种时间差均在限值内'};
  const seconds=value=>value==null?'未知':n(value).toFixed(3)+' 秒';
  const legs=keys=>keys.map(x=>x==='a'?'NO(A)':'YES(B)').join('、');
  const latency=t.slow_legs==null?'请求耗时或上限未知':t.slow_legs.length?legs(t.slow_legs)+' 请求耗时超限':'两腿请求耗时均在限值内';
  const ageAtSend=t.max_exchange_age_at_send<0?'两腿交易所时间均晚于发出时点':'发出时最大盘口年龄 '+seconds(t.max_exchange_age_at_send);
  return `<div id="quoteOrigin" class="researchnote"><b>${esc(age[t.age_stage])} · ${esc(skew[t.skew_source])}</b>
    <p id="latencyTrace">${esc(latency)}。最长耗时 ${seconds(t.request)}，上限 ${seconds(t.latency_limit)}。${t.same_response?'两腿批量请求的收发时点一致。':''}</p>
    <p>${ageAtSend}，两腿收齐时 ${seconds(t.max_age_at_pair)}，上限 ${seconds(t.age_limit)}。</p>
    <p>交易所时间差 ${seconds(t.exchange)}，本地接收差 ${seconds(t.arrival)}，差值上限 ${seconds(t.skew_limit)}。</p>
    ${t.stale_before_send?.length?`<p>按留存时钟，发出前已超龄的腿为 ${esc(legs(t.stale_before_send))}。只缩短本次请求不能消除这一项。</p>`:''}
    <small>根据原始 REST 快照复核。报价时间和实际决策时间可能不同，无法据此推断成交。</small></div>`;
}
async function openCase(c){
  if(!c || !state?.run)return;
  const sequence=++caseRequest, frozen=state.run, context=mode, section=tab;
  try{
    const evidence=await api('/api/detail?mode='+context+'&run='+encodeURIComponent(frozen.id)+'&id='+encodeURIComponent(c.id));
    if(sequence!==caseRequest||section!==tab||context!==mode)return;
    if(evidence.run_id!==frozen.id||evidence.candidate.id!==c.id)throw Error('snapshot_no_longer_retained');
    detail=evidence;
    c=evidence.candidate;
    const q=c.curve?.best, why=reasonText(c.quote_error);
    const cfg=frozen.config,t=evidence.timing;
    const help=q?`<details id="costHelp"><summary>怎么算才达标</summary>
      <p>两边都买齐，按规则正常结算。含费成本最多 ${money(n(q.conditional_payout_floor)-n(q.buffer)-n(cfg.min_net_profit))}，整笔才能在预留后至少剩 ${money(cfg.min_net_profit)}。预留前，最低支付减去含费成本为 ${money(n(q.conditional_payout_floor)-n(q.spend))}。</p>
      <p>风险预留为每笔 ${money(cfg.fixed_cost)} 加每组 ${money(cfg.buffer_per_pair)}。用来给临时变价等误差留余量，尚未按实盘损失校准。模拟账户保留这笔资金，实际手续费已另计。只成交一边的损失可能更大。</p></details>`:
      ['stale_book','asynchronous_books','request_latency_exceeded'].includes(c.quote_error)?quoteTimingExplanation(t):'';
    const text=q?`买入 ${esc(q.quantity)} 组，含费成本 ${money(q.spend)}，最低支付 ${money(q.conditional_payout_floor)}。预留 ${money(q.buffer)} 后，净下界为 ${money(q.net_floor)}。${n(q.quantity)>n(cfg.max_unhedged_shares)?'该规模超过单腿敞口上限。':''}`:esc(why[1]);
    sheet('<small>'+(mode==='demo'?'合成演示':(c.stream_tick?'同步补价 · ':'报价快照 · ')+esc(stamp(c.stream_checked_at||frozen.finished_at)))+'</small><h2>'+esc(describe(c)[2])+'</h2><p>'+text+'</p>'+help+'<div id="detail"></div>');
    renderDetail();
    if(mode==='live'&&state.actions?.workbench){
      $('#detail').insertAdjacentHTML('beforebegin','<button class="link" id="benchFromCase">带入双腿研究台</button>');
      $('#benchFromCase').onclick=()=>openWorkbench(c.a,c.b);
    }
  }catch(e){if(sequence===caseRequest&&section===tab&&context===mode)toast(detailError(e));}
}
const funnelNames={...names,commodities:'大宗商品',sports:'体育',politics:'政治与民调',technology:'科技',business:'商业',
  science:'科学',economy:'经济',geopolitics:'地缘政治',unknown:'未分类',cross_domain:'跨领域',baseline:'同合约基准'};
const gateNames={not_yes_no_market:'结果类型不支持',below_liquidity_filter:'低于流动性门槛',
  negative_risk_or_unknown_unsupported:'负风险结构或状态未知',market_expired_or_unknown_end:'到期或未知',outside_catalog_freshness_window:'目录记录已过期',
  not_accepting_orders:'不接受订单',outside_topic_filter:'不在配置主题范围',below_volume_filter:'低于成交量门槛'};
function excludedList(counts){
  return Object.entries(counts||{}).sort((a,b)=>b[1]-a[1])
    .map(([reason,value])=>`<div><dt>${esc(gateNames[reason]||reason)}</dt><dd>${displayCount(value)}</dd></div>`).join('');
}
function coverageTable(rows,columns,heading='领域'){
  if(!rows.length)return '<p>无该领域的可用记录。</p>';
  return `<div class="tablewrap"><table><thead><tr><th>${esc(heading)}</th>${columns.map(([label])=>'<th>'+label+'</th>').join('')}</tr></thead><tbody>
    ${rows.map(([key,row])=>`<tr><td>${esc(funnelNames[key]||key)}</td>${columns.map(([,field])=>'<td>'+displayCount(row[field])+'</td>').join('')}</tr>`).join('')}</tbody></table></div>`;
}
function eventExplorer(target, category, run) {
  target.innerHTML=`<div class="sectionhead"><h4>查找目录事件</h4><small>最多显示 20 组</small></div>
    <form class="actions" id="eventFind"><label for="eventSearch">事件标题或 ID</label>
    <input id="eventSearch" maxlength="100" placeholder="输入关键词"><button type="submit">查找</button></form>
    <div id="eventResults" aria-live="polite"></div>`;
  const results=target.querySelector('#eventResults');
  const base='/api/discovery/events?mode=live&sector='+encodeURIComponent(category)+'&run='+encodeURIComponent(run);
  let generation=0;
  async function eventLoad(search='',id='') {
    const request=++generation;
    results.textContent='正在读取目录事件…';
    try {
      const data=await api(base+(id?'&event='+encodeURIComponent(id):'&q='+encodeURIComponent(search)));
      if(request!==generation)return;
      if(id){
        const item=data.events[0];
        results.innerHTML=`<p class="smallcopy">目录读取 ${stamp(data.as_of)} · 对照轮次 ${esc(data.run)} · ${stamp(data.run_at)}</p>
          <button class="link" id="eventBack">返回事件列表</button><h4>${esc(item.title)}</h4>
          <p>公开事件 ID ${esc(item.id)} · ${item.eligible} / ${item.markets} 份合格 · ${item.candidates} 个关联候选 · ${item.proven} 个已证明 · ${item.priced} 个可定价</p>
          <p class="smallcopy muted">按市场 ID 关联。规则使用留存版本，过期记录仍可查阅。候选来自冻结轮次。未保存候选时，证据不足以判断是否存在逻辑关系。</p>
          <h4>市场规则</h4>${item.contracts.map(m=>`<details><summary>${esc(m.title)} · ${m.excluded?'受限':'合格'}</summary>
            <p>合约 ${esc(m.id)} · 抓取 ${stamp(m.listed_at)} · 来源 ${esc(m.source||'未留存')}${m.excluded?' · '+esc(gateNames[m.excluded]||m.excluded):''}</p>
            <pre class="rule">${esc(m.rules||'未留存规则。')}</pre></details>`).join('')}
          ${item.markets>item.contracts.length?'<p>只显示前 40 份留存市场。</p>':''}
          <h4>关联候选</h4>${item.relations.length?item.relations.map(c=>`<details><summary>${esc(c.question_a||c.a)} → ${esc(c.question_b||c.b)}</summary>
            <p>${esc(statusLabels[c.status]||c.status)} · ${esc(c.reason||'未保留原因')} · ${c.priced?'保存报价 '+money(c.net_floor):esc(c.quote_error?reasonText(c.quote_error)[0]:'该候选无可定价证据')}</p></details>`).join(''):
            '<p>这一冻结轮次没有保留该事件的跨市场候选。</p>'}
          ${item.candidates>item.relations.length?'<p>只显示前 30 个关联候选。</p>':''}`;
        results.querySelector('#eventBack').onclick=()=>eventLoad(search);
      }else{
        results.innerHTML=`<p>找到 ${data.total} 个公开事件 ID · 无事件 ID 的领域合约 ${data.missing_event_ids} 份。合格且本轮无已证明方向的事件优先显示。</p>
           ${data.events.length?`<ul class="event-results">${data.events.map(e=>`<li><button type="button" class="link" data-event-id="${esc(e.id)}">${esc(e.title)} ${right}</button>
             <small>合格 ${e.eligible} / ${e.markets} · 证明 ${e.proven} / ${e.candidates} · 可定价 ${e.priced}</small></li>`).join('')}</ul>`:'<p>当前目录没有匹配的事件记录。</p>'}`;
        results.querySelectorAll('[data-event-id]').forEach(b=>b.onclick=()=>eventLoad(search,b.dataset.eventId));
      }
    }catch(error){
      if(request===generation){
        const messages={
          catalog_event_not_retained:'事件已超出当前目录留存范围。',
          snapshot_no_longer_retained:'冻结轮次已轮转，重新打开研究漏斗可查看最新轮次。',
        };
        results.textContent=messages[error.message]||'读取失败 · '+actionMessage(error);
      }
    }
  }
  target.querySelector('#eventFind').onsubmit=(event)=>{
    event.preventDefault();
    eventLoad(target.querySelector('#eventSearch').value.trim());
  };
  eventLoad();
}

const explorerStatus={...statusLabels,pool_archive:'留存规则 · 未重验',pool_changed:'版本不一致',unreviewed:'待审核',eligible:'入库时合格',excluded:'入库时未入选',unknown:'未知',quote_pending:'已证明 · 无取价记录'};
const researchNames={existing_retrieval:'既有检索',event_first:'事件优先',core_plus_exploration:'混合探索'};
const labelTopic=(key)=>key==='equity'?'美股与 ETF':key==='mixed'?'标签不同':researchNames[key]||funnelNames[key]||key;
const workbenchError={...statusLabels,
  workbench_clock_history_mismatch:'原始规则、盘口或时钟不能复现存档中的拦截，已停止展示该条结论',
  workbench_price_history_mismatch:'原始规则、卖盘或成本与存档不符，无法复算这份报价',
  deadline_reference_mismatch:'所选目录版本、方向或留存证据不一致。请返回截止日核查重新选择。',
  invalid_deadline_reference:'截止日版本对照仅支持只核查规则。',
  workbench_history_identity_mismatch:'存档编号或摘要不一致，无法显示研究记录',
  no_archived_price:'没有可复算的双腿价格',

  market_metadata_unavailable:'无法取得完整的当前规则或澄清',
  repeat_book_read_limit:'本次记录超过复算读取上限，未输出不完整对照',
  invalid_workbench_history_query:'历史筛选超出范围',
  exception_policies_differ:'两腿异常结算条款不同',
  comparison_not_bound:'研究记录与提名不匹配',
  nomination_evidence_mismatch:'候选核查记录与原始规则版本不符',
  wrong_nomination_direction:'两腿顺序或提名不匹配',
  no_current_independent_proof:'当前规则未能证明 A ⇒ B',
  outside_supported_exact_rule_templates:'规则超出确定性校验范围，需独立核查',
  rule_document_review_pending:'外链规则和截止日期已核对，待独立复审后取价',
  rule_document_reverse_direction:'反向关系不成立，未请求盘口',
  rule_document_market_changed:'外链规则所对应的市场或规则版本已变化',
  rule_document_unavailable:'暂时无法读取官方规则 PDF',
  rule_document_format:'官方规则文件格式或大小异常',
  rule_document_changed:'官方规则 PDF 已变化，需要重新核查',
  rule_document_history_mismatch:'历史规则文件与保存的研究结论不一致',
  workbench_wait_history_mismatch:'推送等待记录无法复算，请核对原始存档',
  push_study_trace_limit:'推送证据超过记录上限，无法独立复算',
  push_study_sequence_unknown:'推送增量缺少可核验的连续序号',
  push_study_evidence_invalid:'推送证据无法核对',
  push_study_history_mismatch:'历史推送记录与定价计算不一致',
  benchmark_threshold_review_pending:'任何合资格结果均适用，正向待独立复审',
  benchmark_shared_selection_unresolved:'两份规则可能选中不同模型，无法确认蕴含',
  benchmark_start_unresolved:'模型结果的观察起点缺证，未请求盘口',
  benchmark_reverse_direction:'反向关系不成立，未请求盘口',
  benchmark_market_changed:'当前基准规则或市场版本发生变化，需要重新核查',
  benchmark_history_mismatch:'历史模型判断与保留的规则证据不一致',
  fed_threshold_review_pending:'同一观察窗口的利率门槛已核对，待独立复审后取价',
  fed_threshold_reverse_direction:'反向关系不成立，未请求盘口',
  fed_threshold_market_changed:'当前利率合约或完整规则有变化，需要重新核查',
  fed_threshold_history_mismatch:'历史利率判断与保存的规则证据不一致',
  treasury_threshold_review_pending:'同一份每日收益率的两个门槛已核对，正向待独立复审',
  treasury_threshold_reverse_direction:'反向关系不成立，未请求盘口',
  treasury_threshold_market_changed:'当前国债合约或完整规则有变化，需要重新核查',
  treasury_threshold_history_mismatch:'历史国债规则与保存的研究证据不一致',
  rule_only_no_book_request:'规则核查完成。本次未请求盘口。',
  invalid_workbench_rule_only:'只核查规则时无法同时监听盘口',
  workbench_rule_only_history_mismatch:'这份规则核查记录与保存的证据不一致',
  manual_deadline_review_pending:'共同事件起点和两条截止条件已核对，待独立复审后取价',
  manual_deadline_start_unresolved:'合同观察起点仍需证据，未请求盘口',
  manual_deadline_reverse_direction:'反向关系不成立，未请求盘口',
  manual_deadline_market_changed:'合约规则或事件版本已变化，需要重新核查',
  manual_deadline_start_outside_window:'共同事件起点无法覆盖合约观察窗口',
  manual_deadline_witness_outside_window:'反例日期与截止条件不一致',
  manual_deadline_history_mismatch:'历史记录与保存的规则推演不一致',
  stale_book:'交易所盘口时间过旧',
  same_condition_complement:'同一二元合约的互补结果',
  asynchronous_books:'两腿盘口时间不同步',
  book_unavailable:'一条或两条腿未返回可用盘口',
  initial_books_passed:'首次盘口已同步，无需复取',
  synchronized_signal:'检测到同步更新，已尝试一次批量 REST 复取',
  retake_watch_timeout:'等候超时，未取得同步盘口',
  waiting_for_depth:'两条腿的盘口尚未齐备',
  retake_stream_unavailable:'行情推送暂不可用',
  retake_stream_disconnected:'行情推送中断',
  retake_frame_limit:'达到本次同步监听上限',
  stream_constraint_or_resolution_change_resnapshot:'交易约束或市场状态变化，需重新研究',
  stream_dependency_unavailable:'未安装行情推送组件',
  read_timeout:'请求超时。可以重试，也可打开历史查看后台是否已完成。',
  workbench_request_in_progress:'上一笔真实取价仍在执行',
  workbench_request_cooldown:'请间隔至少 5 秒后再试',
  invalid_workbench_quantity:'份额超出当前范围或精度',
  clarification_requires_manual_reaudit:'结算澄清需要独立复核',
  unverified_workbench_book_identity:'盘口标的或市场结构无法核实',
  emergency_stop:'研究采集已急停',
};
const workbenchReason=x=>workbenchError[x]||reasonText(x)?.[0]||x||'未记录';
let benchA='',benchB='',benchQuantity='10';
const benchMarketNames=new Map();
function benchReceipt(row){
  if(!row.records?.length&&!row.decision_epoch)return '';
  const r=state.deployment?.archive_replay&&row.archive_replay;
  if(!r)return '<p class="smallcopy">此记录未完成盘口和决策复核。以下内容按原存档显示。</p>';
  const sec=x=>Number.isFinite(x)?x.toFixed(3)+' 秒':'未知';
  const labels=['A 否','B 是'];
  const conditions=r.legs.flatMap((leg,i)=>{
    const legIssues=[];
    if(leg.old)legIssues.push(labels[i]+(leg.old_at_send?' 在请求发出前已过期':' 在决策时超龄'));
    if(leg.slow)legIssues.push(labels[i]+' 请求超时');
    if(leg.future)legIssues.push(labels[i]+' 时间戳超前');
    return legIssues;
  });
  if(r.exchange_block)conditions.push('两腿交易所时间不同步');
  if(r.receipt_block)conditions.push('两腿收到时间不同步');
  const priced=r.state==='price';
  const sources=({per_market:'逐市场澄清请求与合约编号相符',batch:'合并澄清请求与两腿相符',
    unrecorded:'未保存请求清单，无法核查请求范围'})[r.metadata_scope]||'请求范围未知';
  const label=(value,over)=>sec(value)+(over?' · 超限':'');
  return `<section class="researchnote" id="benchReceipt" data-replay="${esc(r.state)}">
    <b>${priced?'原定价和成本已复算':'原时效拦截已复现'}</b>
    ${conditions.length?`<p>${esc(conditions.join('，'))}。</p>`:''}
    <small>原规则证书、澄清记录与双腿卖盘已核对。${esc(sources)}。</small>
    <details ${priced?'':'open'}><summary>逐腿时钟与当时标准</summary>
      <div class="tablewrap"><table><thead><tr><th>买入方向</th><th>发出时距盘口时间</th><th>请求耗时</th><th>决策时年龄</th></tr></thead>
      <tbody>${r.legs.map((leg,i)=>`<tr><td>${labels[i]}</td><td>${label(leg.before_send,leg.old_at_send)}</td><td>${label(leg.latency,leg.slow)}</td><td>${label(leg.age,leg.old)}</td></tr>`).join('')}</tbody></table></div>
      <p>交易所时差 ${label(r.exchange_gap,r.exchange_block)}，收到时差 ${label(r.receipt_gap,r.receipt_block)}。</p>
      <small>当时上限 · 年龄 ${sec(r.age_limit)} · 请求 ${sec(r.latency_limit)} · 时差 ${sec(r.skew_limit)}。按原始精度判定。</small>
    </details>
    <small>仅核对留存数据的内部一致性。${row.retake&&!row.wait_detail?'推送等待过程未由本次复算证明。':''}不能据此推断当前可成交。</small>
  </section>`;
}

function benchWait(row){
  const d=row.wait_detail;
  if(!d)return '';
  const title={replayed:'按留存帧复算',summary_only:'仅有逐腿汇总',unknown:'逐腿情况未知'}[d.state];
  const elapsed=d.elapsed==null?'订阅后时长未知':'订阅请求发出后 '+d.elapsed.toFixed(3)+' 秒';
  const frames=d.frames==null?'总帧数未知':'收到 '+number(d.frames)+' 帧';
  const realFrames=d.state==='replayed';
  const synthetic=row.records?.some(r=>String(r?.raw?.asset_id).startsWith('demo-'));
  const counts=realFrames?' · 深度更新 '+number(d.depth_frames)+' 帧 · 心跳 '+number(d.heartbeats)+' 帧':'';
  const seconds=x=>Math.abs(x)<0.001&&x!==0?'不足 0.001 秒':Math.abs(x).toFixed(3)+' 秒';
  const legs=d.legs?.map((leg,i)=>{
    const clock=d.last_clocks[i], delta=clock?.from_first;
    const change=!clock?'末次时钟未知':delta===0?'与首取时间戳相同':
      '比首取'+(delta>0?'晚 ':'早 ')+seconds(delta);
    const age=!clock?'':(clock.received_age>=0?'收到时年龄 ':'交易所时间超前 ')+seconds(clock.received_age);
    const summary=leg.updates===0?'未记录深度更新':
      number(leg.updates)+' 次更新 · 收到时已过旧 '+number(leg.stale_on_receipt)+' 次';
    const last=!leg.updates?'':'<br>'+change+(age?'<br>'+age:'')+
      '<details><summary>查看末次时间</summary>推送间时间前进 '+number(leg.exchange_advances)+' 次'+
      (clock?'<br>交易所 '+esc(stamp(leg.last_exchange_at))+'<br>本机 '+esc(stamp(leg.last_received_at)):'')+'</details>';
    return '<div><dt>'+(i?'B 是':'A 否')+' · '+esc(i?row.b:row.a)+'</dt><dd>'+summary+last+'</dd></div>';
  }).join('');
  const gates=Object.entries(d.states).map(([key,n])=>esc(workbenchReason(key))+' '+number(n)+' 帧').join(' · ');
  const limit=row.retake.push_study_gate;
  const missing=limit?workbenchReason(limit):row.retake.subscription_sent===false?'连接阶段已超时，未发出订阅请求':'未保留逐帧证据';
  const scope=realFrames?'同一帧可以更新两条腿。仅核对已收到的消息。':esc(missing)+'，无法复核推送过程。';
  return '<section class="researchnote" id="benchWait" data-state="'+esc(d.state)+'">'+
    '<b>'+(synthetic?'合成测试 · ':'')+'推送等待 · '+esc(title)+'</b>'+
    '<p>'+esc(elapsed)+' · '+frames+counts+'</p>'+
    (legs?'<dl id="benchDepthObservation" class="fact-list">'+legs+'</dl>':'')+
    (gates?'<p>'+gates+'</p>':'')+
    '<small>'+scope+'仅凭接收情况无法判断交易所是否有更新。时间戳相同也不能证明深度相同。</small></section>';
}

function sizeNote(issues){
  return (issues||[]).map(v=>{
    const side=v.leg==='B'?'B 是':'A 否';
    if(v.reason==='below_minimum_cash')
      return side+' · 卖盘金额 '+v.measured+' 美元，最低 '+v.minimum+' 美元，还差 '+v.gap+' 美元（不计费用）。';
    const label=v.reason==='insufficient_ask_depth'?'可用卖盘':'申请';
    const limit=v.reason==='insufficient_ask_depth'?'需要':'最低';
    return side+' · '+label+' '+v.measured+' 份，'+limit+' '+v.minimum+' 份，还差 '+v.gap+' 份。';
  }).join(' ');
}

function requestSummary(row){
  const q=row.requested,grid=row.result?.grid;
  if(!grid)return '';
  const outcome=q?'可定价':'未通过';
  const scope=q?'requested':'other_only';
  const over=q&&n(q.quantity)>n(row.config.max_unhedged_shares);
  const headline='原申请 '+row.quantity+' 份'+outcome;
  const subjects=row.a===row.b ? '同合约基准 · '+row.a+' · '+row.markets[row.a].question :
    'A 否 · '+row.a+' · '+row.markets[row.a].question+'\nB 是 · '+row.b+' · '+row.markets[row.b].question;
  const detail=q?'含费成本 '+q.spend+' 美元，风险预留 '+q.buffer+' 美元，条件净下界 '+q.net_floor+' 美元。':
    sizeNote(row.size_detail?.barriers)||workbenchReason(row.quantity_error);
  return '<section id="requestSummary" data-size="'+scope+'">'+
    '<small class="size-subject">'+esc(subjects)+'</small>'+
    '<strong>'+esc(headline)+'</strong><p>'+esc(detail)+'</p>'+
    (over?'<p>该规模超过单腿敞口上限，仅供研究。</p>':'')+
    '<div><span>按当时卖盘和预算，可定价 '+esc(grid.feasible_min)+' 至 '+esc(grid.feasible_max)+' 份</span>'+
    '<button type="button" class="link" id="jumpTrial">按原盘口试算 ↓</button></div></section>';
}

function savedSizeLabel(row){
  if(row.size_state==='requested')return '原申请 '+row.quantity+' 份可定价';
  if(row.size_state==='other_only')return '原申请 '+row.quantity+' 份未通过 · 仅其他规模有报价';
  if(row.size_state==='unverified')return '记录未通过复算 · 申请规模未知';
  if(['positive_conditional_quote','no_positive_size'].includes(row.status))return '存档有报价 · 申请规模待核';
  return workbenchReason(row.reason||row.status);
}

function bindSavedCalculator(box,row,visible){
  const form=box.querySelector('form'), quantity=form.querySelector('input'),
    button=form.querySelector('button'), output=box.querySelector('output');
  let inFlight=false;
  const showAmount=value=>esc(value)+' 美元';
  const legs=(quote)=>['a','b'].map((key,i)=>{
    const leg=quote[key];
    return `<div><dt>${i?'B 是':'A 否'}</dt><dd>${leg.fills.map(level=>
      esc(level.shares)+' × '+esc(level.price)).join(' + ')} · 费用 ${showAmount(leg.fees)}</dd></div>`;
  }).join('');
  const presets=box.querySelectorAll('[data-trial-size]');
  presets.forEach(b=>b.onclick=()=>{
    if(inFlight||!visible())return;
    quantity.value=b.dataset.trialSize;
    form.requestSubmit();
  });
  quantity.oninput=()=>output.replaceChildren();
  form.onsubmit=async event=>{
    event.preventDefault();
    if(inFlight||!visible())return;
    inFlight=true;
    const size=quantity.value.trim();
    button.disabled=quantity.disabled=true;
    presets.forEach(b=>b.disabled=true);
    output.textContent='正在按存档盘口复算…';
    try{
      const params=new URLSearchParams({mode:'live',id:row.id,reprice:size});
      const trial=await api('/api/research/workbench?'+params);
      if(!visible()||!box.isConnected)return;
      if(trial.id!==row.id||trial.basis!=='archived_sell_books'||trial.quantity!==size||
          trial.decided_at!==row.decided_at||!row.size_detail?.revision||
          trial.revision!==row.size_detail.revision)throw Error('workbench_price_history_mismatch');
      const q=trial.quote;
      if(!q){
        output.textContent=[size+' 份 · '+workbenchReason(trial.reason),sizeNote(trial.barriers)].filter(Boolean).join('。');
        return;
      }
      if(q.snapshot_a!==row.result.best.snapshot_a||q.snapshot_b!==row.result.best.snapshot_b||
          q.execution_ready!==false)throw Error('workbench_price_history_mismatch');
      output.innerHTML=`<b>${esc(size)} 份 · 条件净下界 ${showAmount(q.net_floor)}</b>
        <p>含费成本 ${showAmount(q.spend)} ＋ 预留 ${showAmount(q.buffer)} ＝ 资金占用 ${showAmount(q.capital)}。最低支付 ${showAmount(q.conditional_payout_floor)}。</p>
        ${n(size)>n(row.config.max_unhedged_shares)?'<p>超过单腿敞口上限，仅供研究。</p>':''}
        <details><summary>查看逐档买入与两腿费用</summary><dl class="fact-list">${legs(q)}</dl></details>`;
    }catch(error){
      if(visible()&&box.isConnected)output.textContent=workbenchReason(error.message);
    }finally{
      button.disabled=quantity.disabled=false;
      presets.forEach(b=>b.disabled=false);
      inFlight=false;
    }
  };
}

function officeQuestions(note){
  if(!note)return '';
  const exception={
    detention_or_removal:'原文还列明被拘留、实质免职或永久无法履职。分别核查触发时刻与官方认定。',
    acting_excluded:'继续以代理或看守身份履职本身不算离任。另查拘留、实质免职、永久不能履职的条款。',
    announcement_by_cutoff:'公告条件使用 by。若公告正好落在截止时刻，需要核查边界解释。'
  }[note.exception];
  return `<section class="officeQuestions"><h4>原目录中的离任条款 · 待复核</h4>
    <p>辞职或免职公告可以早于实际生效日。${esc(exception)}</p>
    <p>反向反例 · 假设此前没有触发事件，首次合格公告在 ${stamp(note.after_a,{year:true})}（台北）。A 否、B 是，买入 B 否与 A 是每组支付 ${number(note.reverse_payout)} 美元。</p>
    <small>正向仍需确认两边对创建前公告的处理一致，核查官方来源及报道共识。上述情景仅检验原规则，未断言事件发生。</small></section>`;
}

function deadlineContext(report,row){
  const link=report.deadline;
  if(!link)return '';
  const source={batch:'同批核查两份市场澄清',per_market:'分别核查两份市场澄清',
    incomplete:'当前读取不完整',needs_review:'澄清或时间证据需补查'};
  return `<div id="benchDeadline" data-pin="${esc(link.pin)}">
    <p>原目录事件 ${esc(link.event)} · ${esc(source[link.scope]||'证据未知')}。仅核查规则，无取价授权。</p>
    ${row.deadline_context.markets.some(m=>!m._clarification_check)?'<p>旧目录缺少独立的澄清记录。本次核查不能证明当时没有澄清。</p>':''}
    ${link.gap?`<p>待查早段 · ${esc(link.gap[0])} 至 ${esc(link.gap[1])}</p>`:''}
    ${officeQuestions(link.office)}
    <details id="deadlineOriginal"><summary>查看选择时的两份原文</summary>${row.deadline_context.markets.map(renderResearchRules).join('')}</details>
  </div>`;
}

async function compareStudy(box,row,reference){
  const params=new URLSearchParams({mode:'live',id:row.id,compare:'1'});
  if(!row.deadline_context&&reference&&row.a===reference.a.id&&row.b===reference.b.id)params.set('nomination',reference.id);
  const labels={matched:'两腿的留存字段一致',changed:'规则或结算条件有变化',
    clarification_gap:'旧目录缺少澄清核查，不能断定规则刚刚变化',
    missing_current:'本次读取不完整，无法比较',incomplete_frozen:'提名缺少完整版本或时间',
    no_match:'没有同方向的离线提名',unverified_time:'两次读取的时间顺序无法验证',
    ambiguous:'存在多个提名版本，请从候选详情带入指定版本',
    later_component:'组合资料晚于此次核查，无法用作当时的依据',
    later_nomination:'提名晚于本次研究，不能用作当时的依据',
    unverified_clarifications:'澄清证据不足，需人工复核'};
  try{
    const report=await api('/api/research/workbench?'+params);
    if(!box.isConnected)return;
    if(report.deadline?.pin!==row.deadline_context?.pin||report.study!==row.id||report.pair?.[0]!==row.a||report.pair?.[1]!==row.b||
       !Object.hasOwn(labels,report.state)||(params.has('nomination')&&report.legs&&report.nomination!==reference.id))
      throw Error('comparison_not_bound');
    const legs=report.legs||[];
    const component=report.component;
    box.innerHTML=`<h4>${report.deadline?'截止日目录对照':component?'组合条款版本对照':'同方向提名对照'} · ${esc(labels[report.state])}</h4>
      ${deadlineContext(report,row)}
      ${component?`<p>第 ${number(component.index+1)} 条 · 本次只比较目录与核查记录中的市场字段。未重新下载附件，未获独立证明。</p>`:''}
      ${legs.length?`<small>冻结于 ${stamp(report.frozen,{year:true})} · 复核于 ${stamp(report.checked_at,{year:true})}（台北）</small>
      <dl class="fact-list">${legs.map((item,i)=>`<div><dt>${i?'B':'A'} · ${esc(item.market)} · ${esc(item.label||'未列标签')}</dt>
          <dd>${item.changed.length?`差异 ${esc(item.changed.map(k=>k==='clarifications'?'官方澄清':k).join('、'))}`:item.frozen_hash===item.current_hash?'字段一致':'版本不同'}
          · 异常结算 ${esc(item.fallback||'未提供')} · ${item.clarification==='empty_verified_at_read'?'当时无澄清':'澄清需复核'}</dd></div>`).join('')}</dl>
      ${legs.some(l=>!l.prior_check)?(component||report.deadline?'<p>目录入库时未留存两腿完整澄清核查。</p>':'<p>提名时未留存两腿完整澄清核查。对照仅覆盖已记录字段。</p>'):''}
      ${legs.some(l=>l.earlier_notices>0)?'<p>有官方澄清早于目录采集时间。请对照下方原文复核。</p>':''}
      <p>${report.shared_body?'两份正文相同，仍需核对标题中的主体、日期或数字。':'两份正文不同，请逐项核对。'}
      ${report.fallback_differs?'两腿异常结算字段不同。':''}版本一致也不能证明 A ⇒ B。</p>
      ${report.unresolved?`<p>待核查 · ${esc(report.unresolved)}</p>`:''}
      <details><summary>版本指纹和字段差异</summary><pre class="rule">${esc(JSON.stringify(report,null,2))}</pre></details>`:''}`;
    box.dataset.state=report.state;
  }catch(error){
    if(!box.isConnected)return;
    box.textContent='无法比较规则 · '+workbenchReason(error.message);
    box.dataset.state='error';
  }
}

function waitHistory(box,waits,openRecord){
  if(!waits?.timing_failures)return;
  const rows=waits.rows, rest=waits.timing_failures-rows.length;
  const types={replayed:'可逐帧复算',summary_only:'仅有逐腿汇总',unknown:'逐腿未知'};
  const counts=[];
  const choices=Object.entries(types).map(([key,label])=>{
    const count=rows.filter(r=>r.state===key).length;
    counts.push(label+' '+number(count)+' 次');
    return '<option value="'+key+'" '+(count?'':'disabled')+'>'+label+' · '+number(count)+'</option>';
  });
  box.innerHTML=`<b>时效拒绝 ${number(waits.timing_failures)} 次</b>
    <p>等待超时 ${number(waits.timeouts)} 次 · 触及帧数上限 ${number(waits.frame_limits)} 次 · 其他或未记录 ${number(rest)} 次</p>
    ${rows.length?`<p id="waitBreakdown">${counts.join(' · ')}</p>
      <label>等待记录 · 按证据筛选
      <select id="waitFilter"><option value="">全部 · ${number(rows.length)}</option>${choices.join('')}</select></label>
      <div class="actions"><select id="waitStudy" aria-label="选择等待记录"></select>
      <button id="openWait" type="button" class="link">查看原记录</button></div>`:''}
    <small>按已复现的 REST 时效拒绝逐条计数，含只取价一次的组合。推送证据单独核对。</small>`;
  if(!rows.length)return;
  const filter=box.querySelector('#waitFilter'), list=box.querySelector('#waitStudy');
  filter.onchange=()=>{
    list.innerHTML=rows.map((r,i)=>filter.value&&r.state!==filter.value?'':
      `<option value="${i}">${esc(r.a)} → ${esc(r.b)} · ${stamp(r.at)} · ${esc(types[r.state])}</option>`).join('');
  };
  filter.onchange();
  box.querySelector('#openWait').onclick=()=>{
    const row=rows[list.value];
    if(row)openRecord(row.id,row);
  };
}

async function repeatBooks(box,openRecord){
  box.textContent='正在复算历次盘口与原有拦截…';
  const skippedNames={no_verified_book:'缺可复算盘口',not_same_batch:'两腿不在同一批',empty_ask_book:'缺卖盘',
    clock_skew:'上游时钟超前',unknown_version:'未留存代码版本',overlap:'两次读取重叠',unknown_fees:'费用未确认',
    exchange_regression:'交易所时钟倒退',rules_changed:'规则版本不同',policy_changed:'代码、费用或限制不同',quantity_changed:'申请份额不同'};
  const outcome=p=>p.priced?(p.requested_priced?'指定份额可定价':'仅其他规模可定价'):workbenchReason(p.gate);
  const size=p=>!p.priced?'':p.requested_priced?'预留后净下界 '+money(p.net_floor):
    p.size_error==='below_minimum_cash'?'未达到单腿最低金额':workbenchReason(p.size_error);
  const lag=p=>p.lag?(p.lag==='a'?'A 否':'B 是')+' 较早':'时差在限内';
  const transitions={gain:'后来有价',loss:'后来失去报价',both:'两次有价',neither:'两次均受阻'};
  const kind=r=>r.before.priced?(r.after.priced?'both':'loss'):(r.after.priced?'gain':'neither');
  const top=offer=>'$'+String(offer[0])+' × '+String(offer[1]);
  try{
    const d=await api('/api/research/workbench?mode=live&repeats=1');
    if(!box.isConnected)return;
    const omitted=Object.entries(d.skipped).map(([k,n])=>esc(skippedNames[k]||k)+' '+number(n)).join('、');
    const legs=d.links.flatMap(r=>r.legs),moving=legs.filter(l=>l.advance>0);
    box.innerHTML=`<div class="sectionhead"><h3>两次盘口之间</h3><small>读取于 ${stamp(d.read_at)}</small></div>
      <p>按完成时间取最近 ${number(d.included)} / ${number(d.records)} 条，含 ${number(d.rule_only)} 条只核查规则。共 ${number(d.repeated)} 个方向重复尝试取价，${number(d.comparable)} 组相邻记录可比。</p>
      <section id="waitHistory"></section>
      ${omitted?`<p id="repeatOmitted">不作比较 · ${omitted}</p>`:''}
      ${d.links.length?`<p id="repeatMovement">逐腿比较 ${number(legs.length)} 次。交易所时间向前的 ${number(moving.length)} 次中，${number(moving.filter(l=>l.same_asks).length)} 次卖盘各档价格和数量均未变。</p>
        <small>仅比较留存的两次 REST 结果。要求方向、规则、份额、代码、费用和限制一致，只比较决策用的两腿批量请求，按方法、发出与收到时间核对。中间可能有变动，不能据此延长报价有效期。</small>
        <div class="actions"><select id="repeatKind" aria-label="结果变化"><option value="">全部结果</option>
          ${Object.entries(transitions).map(([key,title])=>`<option value="${key}">${title} · ${number(d.links.filter(l=>kind(l)===key).length)}</option>`).join('')}</select>
          <select id="repeatPair" aria-label="市场方向"></select></div>
        <div id="repeatDetail"></div>`:'<p>没有两次满足条件的记录。可先查阅下方单笔研究。</p>'}`;
    waitHistory(box.querySelector('#waitHistory'),d.waits,openRecord);
    if(!d.links.length)return;
    const filter=box.querySelector('#repeatKind'),pair=box.querySelector('#repeatPair'),result=box.querySelector('#repeatDetail');
    function detail(){
      if(!pair.value){result.textContent='未找到符合筛选的相邻记录。';return;}
      const r=d.links[Number(pair.value)];
      result.innerHTML=`<h4>${esc(transitions[kind(r)])} · 申请 ${esc(r.quantity)} 组</h4>
        <p>A 否 · ${esc(r.titles[0])}<br>B 是 · ${esc(r.titles[1])}</p>
        <div class="tablewrap"><table><thead><tr><th>查看原始记录</th><th>决策结果</th><th>交易所时差</th></tr></thead><tbody>
        ${['before','after'].map((key,i)=>{
          const p=r[key];
          return `<tr><td><button class="link" data-visit="${key}">${i?'后次':'前次'} · ${stamp(p.at,{year:true})}</button><br><small>${esc(p.labels.join('、'))}</small></td>
            <td>${esc(outcome(p))}${p.priced?`<br><small>${esc(size(p))}</small>`:''}<br><small>年龄 A / B · ${p.age.map(x=>x.toFixed(2)).join(' / ')} 秒</small></td>
            <td>${p.skew.toFixed(3)} 秒<br><small>${lag(p)}</small></td></tr>`;
        }).join('')}</tbody></table></div>
        <small>接收间隔 ${r.interval.toFixed(2)} 秒 · 年龄上限 ${esc(r.limits[0])} 秒 · 两腿时差上限 ${esc(r.limits[1])} 秒</small>
        ${r.legs.map((l,i)=>`<section class="repeatLeg"><b>${i?'B 是':'A 否'} · ${l.same_asks?'卖盘未变':'卖盘有变化'}</b>
          <p>交易所时间${l.advance?'推进 '+l.advance.toFixed(3)+' 秒':'未变'} · 买盘${l.same_bids==null?'未知':l.same_bids?'未变':'有变化'}</p>
          <small>最优卖价 × 份额 · ${esc(top(l.before_ask))} → ${esc(top(l.after_ask))}</small></section>`).join('')}
        <small>仅核对两次观测点。可定价不代表收益为正。若早期未留存元数据请求清单，该范围仍未验证。</small>`;
      result.querySelectorAll('[data-visit]').forEach(button=>button.onclick=()=>{
        const p=r[button.dataset.visit];
        openRecord(p.id,p);
      });
    }
    filter.onchange=()=>{
      pair.innerHTML=d.links.map((r,i)=>filter.value&&filter.value!==kind(r)?'':
        `<option value="${i}" data-pair="${esc(r.a+'-'+r.b)}">${esc(r.a)} → ${esc(r.b)} · ${stamp(r.after.at)}</option>`).join('');
      detail();
    };
    pair.onchange=detail;
    filter.onchange();
  }catch(error){
    if(box.isConnected)box.textContent='无法比较留存盘口 · '+workbenchReason(error.message);
  }
}

function openWorkbench(a=benchA,b=benchB,nomination=null,deadline=null){
  if(mode!=='live'||!state?.actions?.workbench)return;
  benchA=String(a??'');benchB=String(b??'');
  const sideField=side=>`<div><label>市场 ${side}<input id="bench${side}" inputmode="numeric" pattern="[1-9][0-9]{0,15}" required></label>
    <small id="benchName${side}"></small><button type="button" id="benchFind${side}" class="link">搜索市场 ${side}</button></div>`;
  sheet('<small>真实行情 · 手动研究</small><h2>双腿研究台</h2>'+
    '<p>验证 A ⇒ B，再用两腿的实际卖盘计算买入 A 否、B 是的含费成本。A、B 可填同一个市场 ID 检查 YES + NO 基准。</p>'+
    '<form id="benchForm" class="explorer-filters">'+sideField('A')+sideField('B')+
    '<label>配对份额<input id="benchQuantity" inputmode="decimal" required></label>'+
    '<button type="submit" id="benchSubmit">核查规则并取价</button><button type="submit" id="benchRulesOnly" class="link">只核查规则</button></form>'+
    '<p><label><input type="checkbox" id="benchSynchronize"> 盘口陈旧或不同步时，等待至多 8 秒再尝试复取</label></p>'+
    '<p><label><input type="checkbox" id="benchPushStudy"> 对比推送与 REST 复取，超时也保留有限的逐帧证据</label></p>'+
    (nomination?.deadline?.state==='order_conflict'?`<p id="benchOrderWarning">原提名 ${esc(nomination.a.id)} → ${esc(nomination.b.id)} 的标题与目录截止顺序相反。请先点「只核查规则」。</p>`:'')+
    (nomination&&state.deployment?.rule_comparison?'<p id="benchCompareInfo">已带入冻结提名。点击「只核查规则」可比较同方向的规则版本，不取盘口。</p>':'')+
    (deadline?'<p id="deadlineBinding" role="status"></p>':'')+
    '<p id="benchStatus" role="status"></p><div id="benchResult"></div>'+
    (state.deployment?.repeat_books?'<details id="benchRepeats"><summary>比较历次盘口</summary><section id="benchRepeatData"></section></details>':'')+
    '<div id="benchHistory"></div>');
  const aField=$('#benchA'),bField=$('#benchB'),quantityField=$('#benchQuantity');
  aField.value=benchA;bField.value=benchB;quantityField.value=benchQuantity;
  const sameSelection=()=>deadline&&deadline.a===aField.value&&deadline.b===bField.value;
  if(deadline)$('#benchSubmit').before($('#benchRulesOnly'));
  function saveDraft(){
    benchA=aField.value;benchB=bField.value;benchQuantity=quantityField.value;
    if(deadline)$('#deadlineBinding').textContent=sameSelection()?
      '已带入截止日原文版本。点「只核查规则」保存两次读取的对照，不请求盘口。':
      '组合已变更，本次将不会使用原截止日版本。';
    for(const side of ['A','B']){
      const field=side==='A'?aField:bField;
      $('#benchName'+side).textContent=benchMarketNames.get(field.value)||'';
    }
  }
  for(const input of [aField,bField,quantityField])input.oninput=saveDraft;
  saveDraft();
  const pushOption=$('#benchPushStudy'),synchronizeOption=$('#benchSynchronize');
  pushOption.onchange=()=>{if(pushOption.checked)synchronizeOption.checked=true;};
  synchronizeOption.onchange=()=>{if(!synchronizeOption.checked)pushOption.checked=false;};
  const form=$('#benchForm'),status=$('#benchStatus'),result=$('#benchResult'),list=$('#benchHistory');
  let pending=false;
  const visible=()=>mode==='live'&&form.isConnected&&$('#sheet').open;
  const searchButtons=Array.from(form.querySelectorAll('[id^=benchFind]'));
  searchButtons.forEach(button=>button.onclick=()=>{
    if(pending)return;
    saveDraft();
    const side=button.id.slice(-1);
    openResearchExplorer('markets','',{side,back:()=>openWorkbench(),choose:row=>{
      benchMarketNames.set(String(row.id),row.title);
      openWorkbench(side==='A'?row.id:benchA,side==='B'?row.id:benchB);
    }});
  });
  function show(row, historical){
    const market=(id,side)=>{
      const m=row.markets?.[id];
      return m?`<details><summary>${side} · ${esc(m.question)} · ${esc(id)}</summary>
        <p>Gamma 读取 ${stamp(m._fetched_at)} · 截止 ${stamp(m.endDate)} · 结算来源字段 ${esc(m.resolutionSource||'未填写')}</p>
        <pre class="rule">${esc(m.description||'未提供规则')}</pre>
        ${m.clarifications||m.additionalContext?`<pre class="rule">${esc(JSON.stringify(m.clarifications||m.additionalContext,null,2))}</pre>`:''}</details>`:
        `<p>${side} · ${esc(id)} · ${esc(workbenchReason(row.metadata_errors?.[id]||'未留存原始规则'))}</p>`;
    };
    const clarifications=row.reason==='clarification_requires_manual_reaudit'?[row.a,row.b].map(id=>{
      const m=row.markets[id];
      return {id,items:Array.isArray(m?.clarifications)?m.clarifications:[],context:m?.additionalContext};
    }):[];
    const q=row.requested, best=row.result?.best;
    const documentRule=row.rule_document;
    const proof=row.review?.certificate?.measurement;
    const easternClock=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',
      year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
    const easternDeadline=value=>{
      if(typeof value!=='string')return '—';
      const seconds=Date.parse(value);
      if(!Number.isFinite(seconds))return '—';
      const part=Object.fromEntries(easternClock.formatToParts(seconds).map(({type,value})=>[type,value]));
      return esc(`${part.year}-${part.month}-${part.day} ${part.hour}:${part.minute}`);
    };
    const push=row.push_study, receipt=row.wait_detail?null:row.retake?.depth_observation;
    const metadataReads=row.metadata_reads||[];
    const recovery=metadataReads.find(entry=>entry.attempt===2);
    const metadataStage={market_rules:'规则版本',clarifications:'规则澄清'};
    const metadataState={ok:'成功',timeout:'超时',connection_closed:'连接中断',temporary_dns:'临时 DNS 错误',
      request_failed:'请求失败',http_403:'访问被拒绝',http_429:'接口限流'};
    const deadlineRule=row.review?.reviewer==='manual-deadline-v1'?proof:null;
    const treasuryRule=row.review?.reviewer==='treasury-threshold-v1'?proof:null;
    const fedRule=row.review?.reviewer==='fed-threshold-v1'?proof:null;
    const benchmarkRule=row.review?.reviewer==='benchmark-selection-v1'?proof:null;
    const offeringPDF='https://polymarket-upload.s3.us-east-2.amazonaws.com/IPO+By+-+Rules.pdf';
    const displayed=q||best;
    const price=(x,label)=>`<tr><td>${esc(x.quantity)}<br><small>${label}</small></td><td>${money(x.spend)}</td><td>${money(n(x.a?.fees)+n(x.b?.fees))}</td>
      <td>${money(x.buffer)}</td><td>${money(x.capital)}</td><td>${money(x.conditional_payout_floor)}</td><td>${money(x.net_floor)}</td></tr>`;
    const depth=(i)=>{
      const book=row.records[i]?.raw, levels=book?.asks;
      if(!levels?.length)return '无卖盘记录';
      return [...levels].sort((a,b)=>n(a.price)-n(b.price)).slice(0,5)
        .map(x=>`${esc(x.price)} × ${esc(x.size)}`).join(' · ');
    };
    result.innerHTML=`
      <div class="sectionhead"><h3>${historical?'历史研究记录':'本次已保存的研究'}</h3><small>${stamp(row.finished_at,{year:true})} 台北</small></div>
      ${requestSummary(row)}
      <p id="benchOutcome">${best?('预留后净下界最高 '+esc(best.net_floor)+' 美元 · '+esc(best.quantity)+' 份 · '+
        (row.status==='positive_conditional_quote'?'达到':'未达到')+'收益门槛 '+esc(row.config.min_net_profit)+' 美元'+
        (n(best.quantity)>n(row.config.max_unhedged_shares)?' · 超出单腿敞口上限':'')):esc(workbenchReason(row.reason||row.status))}</p>
      ${historical?benchReceipt(row):''}
      ${row.rules_only?'<p id="benchRuleOnlyScope">只核查规则 · 本次未请求盘口</p>':''}
      ${row.rules_only&&state.deployment?.rule_comparison?'<section id="benchComparison" aria-live="polite">正在比对已保存的规则…</section>':''}
      ${row.source==='live_public_market_metadata'&&!row.rules_only?'<p>仅存失败摘要，规则和结论无法复算。</p>':''}
      ${row.retake?`<p>同步复取 · ${esc(workbenchReason(row.retake.status))}
        ${row.initial_quote?` · 初次 ${esc(workbenchReason(row.initial_quote.reason))} ${stamp(row.initial_quote.decided_at)}`:''}</p>`:''}
      ${row.push_comparison_requested||push?`<details open id="benchPushResult"><summary>同步推送与 REST 对照</summary>
        <p>推送观察 ${esc(workbenchReason(push?.decision||row.retake?.push_study_gate||row.retake?.status||row.reason))}
          ${push?.best?` · ${esc(push.best.quantity)} 份，条件净下界 ${money(push.best.net_floor)}`:''}</p>
        <p>${row.retake?.status==='synchronized_signal'?'REST 复取':'首次 REST'} ${esc(workbenchReason(row.reason||row.status))}。推送结果用于研究。</p></details>`:''}
      ${benchWait(row)}
      ${receipt?`<details id="benchDepthObservation"><summary>推送更新与两腿时钟</summary>
        <dl class="fact-list">${receipt.legs.map((leg,i)=>`<div><dt>${i?'B 是':'A 否'}</dt>
          <dd>${number(leg.updates)} 次更新 · 其中 ${number(leg.stale_on_receipt)} 次收到时盘口已过旧
            ${leg.last_received_at?`<br>最后盘口 ${leg.last_exchange_at?stamp(leg.last_exchange_at):'时间未知'} · 本机收到 ${stamp(leg.last_received_at)}`:'<br>这次等待没有收到该腿的新盘口'}</dd></div>`).join('')}</dl>
        <p>${Object.entries(receipt.states).map(([state,count])=>`${esc(state==='synchronized_signal'?'捕捉到同步盘口':workbenchReason(state))} ${number(count)} 帧`)
          .join(' · ')||'本次等待没有可核查的盘口更新'}</p></details>`:''}
      ${metadataReads.length?`<details id="benchMetadataReads"><summary>规则来源 · Gamma${recovery?` · ${recovery.state==='ok'?'已恢复':'重试仍未通过'}`:''}</summary>
        ${metadataReads.map(entry=>`<p>${esc(metadataStage[entry.stage]||entry.stage)}${entry.stage==='clarifications'&&entry.market_ids.length===2?'（两腿同次读取）':''} · ${esc(entry.market_ids.join(' / '))}
          · ${entry.attempt===2?'重试':'首次读取'} · ${esc(metadataState[entry.state]||entry.state)}</p>`).join('')}</details>`:''}
      ${clarifications.length?`<details open id="benchClarificationGate"><summary>需要复核的官方澄清</summary>
        ${clarifications.map((leg,i)=>`<div class="bench-clarification"><h4>${i?'B':'A'} · ${esc(leg.id)}</h4>
          ${leg.items.map(item=>`<p>澄清 ${esc(item.id)} · ${stamp(item.createdAt)}</p>
            <pre class="rule">${esc(item.content||'上游未提供文本')}</pre>`).join('')||
            (leg.context?`<pre class="rule">${esc(typeof leg.context==='string'?leg.context:JSON.stringify(leg.context))}</pre>`:'<p>该腿没有单独的澄清记录。</p>')}</div>`).join('')}</details>`:''}
      ${row.review?`<p>规则判断 ${pill(row.review.status)} · ${esc(workbenchReason(row.review.reason))}</p>
        <details><summary>证明依据、假设与反例</summary><pre class="rule">${esc(JSON.stringify(row.review,null,2))}</pre></details>`:''}
      ${benchmarkRule?`<details id="benchBenchmarkSelection"><summary>评测对象与门槛</summary>
        <dl class="fact-list">
          <div><dt>选择口径</dt><dd>${benchmarkRule.selection==='any'?'任何合资格的模型':'下一次符合条件的模型'}</dd></div>
          <div><dt>市场 A / B</dt><dd>${benchmarkRule.operator==='>='?'准确率至少':'排名进入前'} ${esc(benchmarkRule.level_a)} / ${esc(benchmarkRule.level_b)}${benchmarkRule.operator==='>='?'%':' 名'}</dd></div>
          <div><dt>严格合约起点 − 宽松合约起点</dt><dd>创建 ${esc(benchmarkRule.opening_offsets_seconds.createdAt)} 秒 · 开放 ${esc(benchmarkRule.opening_offsets_seconds.startDate)} 秒</dd></div>
          <div><dt>同一模型时的反向反例</dt><dd>数值 ${esc(benchmarkRule.same_model_witness.value)} · 每对支付 0 美元</dd></div>
          ${benchmarkRule.split_witness?`<div><dt>若选中不同模型</dt><dd>严格合约的结果 ${esc(benchmarkRule.split_witness.strict_value)}、宽松合约的结果 ${esc(benchmarkRule.split_witness.broad_value)} 时，正向组合也可支付 0 美元。</dd></div>`:''}
        </dl><p>规则指定来源 ${esc(benchmarkRule.source)}</p></details>`:''}
      ${fedRule?`<details id="benchFedThreshold"><summary>共同利率口径与两个门槛</summary>
        <p>联邦基金目标区间的有效上限 · <a href="https://www.federalreserve.gov/monetarypolicy/openmarket.htm" target="_blank" rel="noopener noreferrer">美联储原始来源</a></p>
        <dl class="fact-list">
          <div><dt>共同窗口（美东）</dt><dd>${easternDeadline(fedRule.start)} 至 ${easternDeadline(fedRule.cutoff)}</dd></div>
          <div><dt>市场 A / B</dt><dd>不高于 ${esc(fedRule.level_a)}% / ${esc(fedRule.level_b)}%</dd></div>
          <div><dt>反向反例</dt><dd>最低上限为 ${esc(fedRule.reverse_witness.minimum_upper_bound_pct)}% 时，反向组合每对支付 ${esc(fedRule.reverse_witness.basket_payout)} 美元。</dd></div>
        </dl></details>`:''}
      ${treasuryRule?`<details id="benchTreasuryThreshold"><summary>共同收益率口径与两个门槛</summary>
        <p>美国财政部公布的每日两年期国债平价收益率</p>
        <dl class="fact-list">
          <div><dt>观察日期</dt><dd>${esc(treasuryRule.first_date)} 至 ${esc(treasuryRule.last_date)}</dd></div>
          <div><dt>市场 A / B</dt><dd>至少 ${esc(treasuryRule.level_a)}% / ${esc(treasuryRule.level_b)}%</dd></div>
          <div><dt>反向反例</dt><dd>最高有效收益率为 ${esc(treasuryRule.reverse_witness.maximum_yield_pct)}% 时，反向组合每对支付 0 美元。</dd></div>
        </dl></details>`:''}
      ${deadlineRule?`<details id="benchDeadlineWindow"><summary>共同事件与两个截止日期</summary>
        <p>${esc(deadlineRule.criterion)}</p>
        <dl class="fact-list">
          <div><dt>共同最早生效时点（美东）</dt><dd>${deadlineRule.eligible_from?easternDeadline(deadlineRule.eligible_from):'待核实'}</dd></div>
          <div><dt>A 截止（美东）</dt><dd>${easternDeadline(deadlineRule.cutoff_a)}</dd></div>
          <div><dt>B 截止（美东）</dt><dd>${easternDeadline(deadlineRule.cutoff_b)}</dd></div>
        </dl>${deadlineRule.window_start_basis==='market_creation'?`<p>两份规则均从各自合约创建起算。晚截止合约早创建 ${esc(deadlineRule.broad_created_before_narrow_seconds)} 秒。</p>`:''}
        ${deadlineRule.unmatched_start?.length?`<p>早截止合约早创建 ${esc(deadlineRule.unmatched_start_seconds)} 秒。这段时间是否纳入观察仍需核实。</p>`:''}<p>核查来源 ${esc(deadlineRule.source)}</p></details>`:''}
      ${documentRule&&proof?`<details id="benchRuleDocument"><summary>官方 IPO 规则 PDF</summary>
        <p>${documentRule.url===offeringPDF?`<a href="${offeringPDF}" target="_blank" rel="noopener noreferrer">打开官方原文</a>`:'官方原文'}
          · 读取 ${stamp(documentRule.observed_at)}</p>
        <dl class="fact-list">
          <div><dt>A · 文件公布最迟时间（美东）</dt><dd>${easternDeadline(proof.document_cutoff_a)}</dd></div>
          <div><dt>B · 文件公布最迟时间（美东）</dt><dd>${easternDeadline(proof.document_cutoff_b)}</dd></div>
        </dl>
        <p>SHA-256 <code>${esc(documentRule.sha256)}</code></p></details>`:''}
      ${market(row.a,'A')}${market(row.b,'B')}
      ${row.timing.length?`<h3>卖盘证据</h3><p>交易所两腿差 ${row.exchange_skew_seconds==null?'—':n(row.exchange_skew_seconds).toFixed(3)+' 秒'} ·
        本机接收差 ${row.receipt_skew_seconds==null?'—':n(row.receipt_skew_seconds).toFixed(3)+' 秒'} · 取价时 ${stamp(row.decided_at)}</p>
        <dl class="fact-list">${['A 否','B 是'].map((label,i)=>{
          const t=row.timing[i];
          return `<div><dt>${label}</dt><dd>${t?`${esc(t.method)} · 盘口 ${stamp(t.exchange)} · 收到 ${stamp(t.received)} ·
            年龄 ${n(t.age_seconds).toFixed(2)} 秒 · 请求 ${n(t.latency_seconds).toFixed(3)} 秒<br>最优五档 ${depth(i)} · 共 ${esc(t.ask_levels)} 档`:'未返回盘口'}</dd></div>`;
        }).join('')}</dl>`:''}
      ${row.book_errors&&Object.keys(row.book_errors).length?`<details><summary>上游取价错误</summary><pre class="rule">${esc(JSON.stringify(row.book_errors,null,2))}</pre></details>`:''}
      ${row.quantity_error&&!best?`<p>选定的份额无法定价 · ${esc(workbenchReason(row.quantity_error))}</p>`:''}
      ${displayed?`<div class="tablewrap"><table><thead><tr><th>份额</th><th>含费成本</th><th>其中费用</th><th>风险预留</th><th>所需资金</th><th>最低支付</th><th>净下界</th></tr></thead>
        <tbody>${q?price(q,n(best.quantity)===n(q.quantity)?'原申请 · 净下界最高':'原申请'):''}${best&&(!q||n(best.quantity)!==n(q.quantity))?price(best,'净下界最高'):''}</tbody></table></div>
        <p>共同盘口深度 ${esc(displayed.common_depth)} 份。净下界以两腿买齐及正常二元结算为条件。
          ${n(displayed.quantity)>n(row.config.max_unhedged_shares)?'该规模超过单腿敞口上限。':'实际成交情况仍需检验。'}</p>
        <details><summary>逐腿费用与最低订单</summary><dl class="fact-list">${displayed.conditions.map((c,i)=>
          `<div><dt>${i?'B 是':'A 否'}</dt><dd>费用 ${money((i?displayed.b:displayed.a).fees)} · 最低 ${esc(c.minimum_shares)} 份及 ${money(c.minimum_cash)}
            · 价格档距 ${esc(c.tick)} · 费用来源 ${esc(c.source)}</dd></div>`).join('')}</dl></details>`:''}
      ${best?`<section id="savedCalculator">
        <div class="sectionhead"><h3>用当时的卖盘试算</h3><small>${historical?'原报价已复算一致':'已保存盘口'}</small></div>
        <p>固定在 ${stamp(row.decided_at)} · 按当时规则和预算可定价 ${esc(row.result.grid.feasible_min)}–${esc(row.result.grid.feasible_max)} 份。只读回放，不会重新取价或写入历史。</p>
        <form><label for="savedQuantity">配对份额</label>
          <input id="savedQuantity" inputmode="decimal" value="${esc(row.quantity)}" required>
          <button class="primary">复算历史成本</button></form>
        <div class="size-presets">
          <button type="button" id="originalTrial" data-trial-size="${esc(row.quantity)}">原申请 ${esc(row.quantity)} 份</button>
          <button type="button" id="minimumTrial" data-trial-size="${esc(row.result.grid.feasible_min)}">最低可定价 ${esc(row.result.grid.feasible_min)} 份</button>
        </div>
        <output role="status" aria-live="polite"></output>
      </section>`:''}
      <details><summary>完整证据及参数 · ${esc(row.id)}</summary><pre class="rule">${esc(JSON.stringify(row,(key,value)=>['pdf_base64','trace'].includes(key)?undefined:value,2))}</pre></details>`;
    const comparison=result.querySelector('#benchComparison');
    if(comparison)compareStudy(comparison,row,nomination);
    if(best){
      const calculator=result.querySelector('#savedCalculator');
      bindSavedCalculator(calculator,row,visible);
      result.querySelector('#jumpTrial').onclick=()=>{
        calculator.scrollIntoView({block:'center'});
        calculator.querySelector('input').focus({preventScroll:true});
      };
    }
  }
  let historyPage=0,historyQuery='',historyRequest=0,historyDetail=0,pricedOnly=false;
  async function openStudy(ident,receipt=null){
    if(pending)return;
    const detail=++historyDetail;
    result.replaceChildren();
    status.textContent='正在检查研究存档…';
    try{
      const bound=receipt?'&repeats=1&revision='+encodeURIComponent(receipt.revision):'';
      const row=await api('/api/research/workbench?mode=live&id='+encodeURIComponent(ident)+bound);
      if(visible()&&!pending&&detail===historyDetail){
        if(row.id!==ident||receipt&&(!row.archive_replay||row.decided_at!==receipt.at||
          row.review?.certificate_id!==receipt.certificate||
          row.records?.length!==2||receipt.snapshots.some((id,i)=>row.records[i]?.snapshot_id!==id)))
          throw Error('workbench_history_identity_mismatch');
        aField.value=row.a;bField.value=row.b;quantityField.value=row.quantity;
        saveDraft();
        status.textContent='';
        show(row,true);
        if(receipt||row.result)result.scrollIntoView({block:'start'});
      }
    }catch(error){if(visible()&&detail===historyDetail)status.textContent=workbenchReason(error.message);}
  }
  async function history(){
    const request=++historyRequest;
    try{
      const params=new URLSearchParams({mode:'live',archive:'1',page:String(historyPage),q:historyQuery,priced:pricedOnly?'1':'0'});
      const data=await api('/api/research/workbench?'+params);
      if(!visible()||request!==historyRequest)return;
      list.innerHTML=`<h3>研究历史</h3><form id="benchHistorySearch" class="actions">
        <label for="benchHistoryQuery">查找已保存的研究</label>
        <input id="benchHistoryQuery" maxlength="32" value="${esc(historyQuery)}" placeholder="市场 ID 或研究记录 ID">
        <button>查询</button><button type="button" id="pricedOnly" class="link" aria-pressed="${pricedOnly}">${pricedOnly?'显示全部记录':'筛选有报价存档'}</button></form><p id="benchHistoryCount">${displayCount(data.total)} 条记录</p>`+
        (data.rows.length?data.rows.map(row=>
        `<p><button type="button" class="link" data-study="${esc(row.id)}">${esc(row.a)} → ${esc(row.b)}</button>
        · ${stamp(row.finished_at)} · ${esc(savedSizeLabel(row))}
        ${row.title_a||row.title_b?`<br><small>${esc(row.title_a||row.a)}${row.b===row.a?' · 同合约':` → ${esc(row.title_b||row.b)}`}</small>`:''}
        ${row.archive_sources?.length?' · 归档 '+esc(row.archive_sources.join('、')):''}</p>`).join('')
        :'<p>没有符合条件的研究记录。</p>')+
        (data.total>data.size?`<div class="actions"><button type="button" data-history-page="prev"
          ${historyPage===0?'disabled':''}>上一页</button><button type="button" data-history-page="next"
          ${(historyPage+1)*data.size>=data.total?'disabled':''}>下一页</button></div>`:'');
      list.querySelector('form').onsubmit=event=>{
        event.preventDefault();
        historyQuery=list.querySelector('input').value.trim();
        historyPage=0;
        history();
      };
      list.querySelector('#pricedOnly').onclick=()=>{
        pricedOnly=!pricedOnly;
        historyQuery=list.querySelector('input').value.trim();
        historyPage=0;
        history();
      };
      list.querySelectorAll('[data-history-page]').forEach(button=>button.onclick=()=>{
        historyPage+=button.dataset.historyPage==='next'?1:-1;
        history();
      });
      list.querySelectorAll('[data-study]').forEach(button=>button.onclick=()=>openStudy(button.dataset.study));
    }catch(error){if(visible()&&request===historyRequest)list.textContent='历史记录不可用 · '+workbenchReason(error.message);}
  }
  const repeats=$('#benchRepeats');
  if(repeats)repeats.ontoggle=()=>{
    const section=document.createElement('section');
    repeats.querySelector('section').replaceWith(section);
    if(repeats.open)repeatBooks(section,openStudy);
  };
  form.onsubmit=async event=>{
    event.preventDefault();
    if(pending)return;
    if(repeats)repeats.open=false;
    saveDraft();
    const rules_only=event.submitter?.id==='benchRulesOnly';
    const binding=rules_only&&sameSelection()?{deadline_pin:deadline.pin}:{};
    const quantity=benchQuantity,synchronize=!rules_only&&synchronizeOption.checked,compare_push=!rules_only&&pushOption.checked;
    pending=true;
    ++historyDetail;
    const submitButtons=form.querySelectorAll('button[type=submit]');
    submitButtons.forEach(button=>button.disabled=true);
    searchButtons.forEach(search=>search.disabled=true);
    delete status.dataset.failure;
    status.textContent=rules_only?'正在核查当前规则与官方澄清…':synchronize?'检查结算规则与卖盘。必要时等待同步更新…':'正在核对当前结算规则与公开卖盘…';
    result.replaceChildren();
    try{
      const row=await api('/api/research/workbench',{method:'POST',timeoutMs:synchronize?40000:25000,
        headers:{'Content-Type':'application/json','X-Lab-Action':'1'},
        body:JSON.stringify({mode:'live',a:benchA,b:benchB,quantity,synchronize,compare_push,rules_only,...binding})});
      if(visible()){status.textContent='结果已保存。';show(row,false);await history();}
    }catch(error){
      if(visible()){
        status.dataset.failure=String(error.status||'transport');
        status.textContent=workbenchReason(error.message)+(error.status?' · HTTP '+error.status:'');
        if(error.message==='read_timeout')status.textContent+=' 请先查看已保存记录，避免重复请求。';
      }
    }
    finally{
      pending=false;submitButtons.forEach(button=>button.disabled=false);
      searchButtons.forEach(search=>search.disabled=false);
    }
  };
  history();
}

function showComponents(target,record,canSelect,rules){
  const c=record.compound,all=c.operator==='all',doc=c.document;
  const labels={screened:'条款对应 · 待独立复核',counterexample:'有反例',unresolved:'缺关键依据',unchecked:'仅文字匹配 · 未核查'};
  const notes={
    pledge:'附件第 2 条要求公开承诺不加入北约。两边均允许单方或有期限的承诺。若组合成立，单项截止时间不早于组合。反过来，只有承诺而没有签署和平文件，组合可以不成立。',
    signature:'附件第 3 条要求乌方授权签字和符合范围的和平文件。两边都排除局部或临时安排，不要求俄方签字。单独签署路线图仍可能缺少不加入北约的承诺。',
    later_effect:'假设年底前签好符合条件的长期和平路线图，同时有公开承诺和正式停火协议，但停火仅维持两天。组合可以为是，单项要求实际生效并连续维持十个日历日，结果为否。买入两腿合计支付 $0。',
    later_event:'假设到 2026 年底组合所列事件都未发生，随后在 B 截止前才首次发生该项事件。A 和 B 可同时为是，两份否合计支付 $0。',
    earlier_quake:'独立地震合约从 2025 年 12 月 8 日美东中午开始，组合在 12 月 29 日创建。若只在额外区间发生达标地震，其他条件都未触发，两份否可同时落空。要先核对 USGS 历史和修订时点。',
    earlier_scope:'独立合约从 2025 年 7 月 3 日开始，早于组合。若只在额外区间短时满足条件，两份否可能都不支付。需核对这段历史。',
    cutoff_unclear:'组合从创建起算，附件写 11:59 ET，未写明上午或下午。需分别核实起点、截止时刻、例外条款及此前是否已有符合条件的事实。'
  };
  const legs=all?'NO(A) + YES(B)':'NO(A) + NO(B)';
  const sections=c.clauses.map((text,index)=>({text,index,count:c.links.filter(h=>h.index===index).length}));
  const linked=sections.filter(x=>x.count);
  target.innerHTML=`<div class="sectionhead"><h3>${all?'需要全部条件':'任一条件触发即为否'}</h3>
    <small>${linked.length} / ${sections.length} 条找到对应标题</small></div>
    <p>${all?'检查组合 A 成立能否推出单项 B 成立。':'检查 A 和 B 是否可能同时成立。这里两条腿都买否。'} 仅对照历史规则。</p>
    <details id="componentSources"><summary>全部条款与附件版本</summary>
      <ol>${sections.map(x=>`<li>${esc(x.text)} · ${x.count} 个标题匹配</li>`).join('')}</ol>
      ${doc?`<a href="${esc(doc.url)}" target="_blank" rel="noopener noreferrer">查看官方 PDF</a>
      <p>开发侧核对附件 · 文件留存 ${stamp(doc.received_file_mtime,{year:true})} · ${number(doc.bytes)} 字节。链接内容可能更新。</p>
      <code>${esc(doc.sha256)}</code>`:'<p>缺少对应版本的附件核对记录。</p>'}
    </details>
    ${c.matched>c.links.length?`<p>仅展示前 ${c.links.length} 对，另有 ${c.matched-c.links.length} 对未展示。</p>`:''}
    ${linked.length?`<label>组合 A 的条件<select id="componentClause">${linked.map(x=>`<option value="${x.index}">${x.index+1}. ${esc(x.text)} (${x.count})</option>`).join('')}</select></label>
      <label>单项市场 B<select id="componentPeer"></select></label>
      <div id="componentFinding" aria-live="polite"></div>`:'<p>当前合格目录中未找到跨事件标题匹配。其他名称或未收录的市场仍有可能对应。</p>'}`;
  if(!linked.length)return;
  const clause=target.querySelector('#componentClause'),peer=target.querySelector('#componentPeer');
  const detail=target.querySelector('#componentFinding');
  function show(){
    const hit=c.links[Number(peer.value)],b=hit.market;
    const bad=all?2:3;
    const hint=hit.note&&notes[hit.note.case];
    detail.innerHTML=`<b>${esc(labels[hit.state]||labels.unchecked)}</b>
      <p>${esc(hint||'标题只用来找线索，尚未确认单项定义、时间窗口和争议处置。')}</p>
      <p>正常二元结算，每腿一份。表内是支付额，未扣成本。</p>
      <table><thead><tr><th>A</th><th>B</th><th>${legs}</th></tr></thead>
      <tbody>${c.payouts.map((value,i)=>`<tr ${i===bad?'class="componentRisk"':''}><td>${i>=2?'是':'否'}</td><td>${i%2?'是':'否'}</td><td>$${esc(value)}${i===bad?' · 需排除':''}</td></tr>`).join('')}</tbody></table>
      <p>未确认当前澄清、附件版本和异常结算。未获定价许可。</p>
      ${canSelect&&all&&hit.state==='screened'?'<button id="componentTransfer">带入双腿研究台核查</button><p>仅带入市场编号和名称。请点「只核查规则」，历史笔记不会代替当前规则核验。</p>':''}
      <details id="componentCompare"><summary>核对两份规则及版本</summary>
        <small>A · ${esc(record.id)} · ${esc(c.pin)}<br>B · ${esc(b.id)} · ${esc(hit.pin)}</small>
        ${rules(record.rules)}${rules(b)}</details>`;
    const transfer=detail.querySelector('#componentTransfer');
    if(transfer)transfer.onclick=()=>{
      benchMarketNames.set(record.id,record.title);benchMarketNames.set(b.id,b.question);
      openWorkbench(record.id,b.id);
    };
  }
  clause.onchange=()=>{
    const hits=c.links.map((h,i)=>({...h,i})).filter(h=>h.index===Number(clause.value));
    hits.sort((a,b)=>Date.parse(a.market.endDate)-Date.parse(b.market.endDate));
    peer.innerHTML=hits.map(h=>`<option value="${h.i}">${esc(h.market.question)} · ${esc(h.market.id)}</option>`).join('');
    show();
  };
  peer.onchange=show;
  const exact=c.links.findIndex(hit=>hit.market.id===record.selected_peer);
  const title=record.search?record.search.toLowerCase():'';
  const index=exact>=0?exact:c.links.findIndex(hit=>title&&(
    c.clauses[hit.index].toLowerCase().includes(title)||hit.market.question.toLowerCase().includes(title)));
  if(index>=0)clause.value=String(c.links[index].index);
  clause.onchange();
  if(exact>=0){peer.value=String(exact);show();}
}

function showBoundaries(target,result,canSelect,rules){
  const {family,choices,version}=result.boundary;
  const meteor=family==='meteor',unit=meteor?' kt':'%';
  const premise=meteor?'2026 年天然流星体 · 按 NASA JPL 的 Impact Energy 取最大值。1 兆吨等于 1,000 千吨。':
    '2027 年美东时间 · 联邦基金目标区间上限的最高值，含临时调整生效时点。';
  const risk=meteor?'需核对年初边界、流星体认定、数据是否完整及各市场是否采用相同的替代报道。':
    '需核对提前结算、替代基准、七日更正与异常平分。';
  target.innerHTML=`<h3>门槛对照 · 待核查</h3><p>${premise}</p>
    <label class="explorer-filters">选另一份同类规则
    <select id="comparePeer">${choices.map((c,i)=>`<option value="${i}">${esc(c.peer.question)}</option>`).join('')}</select></label>
    <div id="boundaryCase"></div>`;
  const select=target.querySelector('select'),host=target.querySelector('#boundaryCase');
  function show(){
    const c=choices[select.selectedIndex],lo=esc(c.lower)+unit,hi=esc(c.upper)+unit;
    const rowNames=['低于 '+lo,'恰好 '+lo,'恰好 '+hi];
    const trace=(c.reviews||[]).map((r,i)=>{
      const stage=r.reason==='model_budget_exhausted'&&r.status==='needs_review'?'待审 · 当轮缺名额':
        r.status?explorerStatus[r.status]||r.status:'未见同版本记录';
      const quote=r.requested==null?'请求记录未知':r.requested?'有请求标记，结果另查':'未见请求标记';
      return `${i?'反向':'正向'} · ${esc(stage)} · ${quote}`;
    });
    host.innerHTML=`<p><b>高门槛 A ${hi} → 低门槛 B ${lo}</b><br>
      假设两边用同一个观测值，且均正常二元结算。每边各一份，仅看支付额，不含买入成本。</p>
      <div class="tablewrap"><table><thead><tr><th>最大值</th><th>NO(A) + YES(B)</th><th>反向组合</th></tr></thead>
      <tbody>${c.payouts.map(([ab,ba],i)=>`<tr><td>${rowNames[i]}</td><td>$${esc(ab)}</td><td>$${esc(ba)}</td></tr>`).join('')}</tbody></table></div>
      <p>反例 · 最高只到 ${lo} 时，买低门槛的否与高门槛的是，两边都不支付。</p>
      <p>${risk} 若高门槛判是、低门槛判否，正向也会支付 $0。这里仅比较规则，尚未证明。</p>
      <p id="versionTrace">同版本采集队列<br>${trace.join('<br>')||'队列未知'}</p>
      ${canSelect?'<button id="inspectBoundary">带入双腿研究台核查</button>':''}
      <details><summary>核对另一份原文及两个版本</summary>
        <p class="rulehash">当前记录 ${esc(result.id)} · ${esc(version)}<br>对照记录 ${esc(c.peer.id)} · ${esc(c.peer_version)}</p>
        ${rules(c.peer)}</details>`;
    if(canSelect)host.querySelector('#inspectBoundary').onclick=()=>{
      benchMarketNames.set(String(result.id),result.title);
      benchMarketNames.set(String(c.peer.id),c.peer.question);
      openWorkbench(c.high,c.low);
    };
  }
  select.onchange=show;
  show();
}

const admissionStages={deferred:'满队暂缓',transient:'临时准入',queued:'原队列已有',fresh:'未见采集器取价的证明',focus:'跨事件精读'};
function admissionSummary(result,stage){
  const x=result.summary;
  const batches=x.batches.map(b=>`<p>${stamp(b.as_of,{year:true})} · ${number(b.eligible)} 份合格输入 → ${number(b.retrieved)} 个方向
    · 暂缓 ${number(Object.values(b.gates.deferred).reduce((a,v)=>a+v,0))} 个。
    同取 ${number(b.no_repeat_members.directions)} 条，同源线索按原序覆盖 ${number(b.retrieval_order.event_ids)} 个事件 ID，去重后 ${number(b.no_repeat_members.event_ids)} 个。</p>`).join('');
  return `<section id="admissionScope" class="researchnote">
    <small>本机历史快照 · 台北时间 · 当前版本离线复算</small>
    <h3>${number(x.deferred)} 条暂缓方向中，${number(x.deferred_proven)} 条有条件证明</h3>
    <p>全部 ${number(x.total)} 条检索记录，按方向与规则版本去重为 ${number(x.unique_keys)} 条。仅复算满队准入，后续排名与实际取价未知。</p>
    <div class="actions">${['deferred','queued','transient','fresh','focus',''].map(k=>`<button class="link" data-audit="${k}" aria-pressed="${stage===k}" ${stage===k?'disabled':''}>${esc(admissionStages[k]||'全部方向')}${k==='focus'?' · '+number(x.reading_list):k==='fresh'?' · '+number(x.fresh_proven):''}</button>`).join('')}</div>
    ${stage==='fresh'?`<p id="admissionEarlier">只按本机采集器的无向对记录筛选。全样本 ${number(x.fresh_proven)} 条中，${x.previous_overlap==null?'未载入早期实验名单':number(x.previous_overlap)+' 条涉及早期实验覆盖的事件 ID'}。同一事件换门槛不计为新事件。</p>`:''}
    ${stage==='focus'?'<p>同源、共享结算短语且没有重复使用事件 ID。只供阅读，不能据此判断逻辑关系或经济独立性。</p>':''}
    <details><summary>样本、领域与归因</summary>${batches}
      <p>统计为筛选前的全部快照。按体育标记和标题粗分，两腿标签不同时标为混合。精读仅选暂缓、待审、没有在先取价证据的不同事件，按原检索顺序跳过已用事件 ID。短语来自肯定结算条件，样本内最多出现于 12 份规则。</p>
      <pre class="rule">${esc(JSON.stringify(x,null,2))}</pre></details>
    ${result.cases.length?`<details id="auditCases"><summary>双向反例 · ${number(result.cases.length)} 组开发侧核查</summary>
      <p>以下案例来自完整样本，独立于列表筛选。未获独立确认。</p>
      ${result.cases.map(r=>`<p><button class="link" data-case="${esc(r.id)}">${esc(r.label)}</button></p>`).join('')}</details>`:''}
    </section>`;
}

function admissionDetail(x){
  return `<section class="researchnote" id="admissionNote">
    <small>台北 ${stamp(x.last_review,{year:true})} 的历史输入 · 当前程序复算</small>
    <h3>${esc(admissionStages[x.stage])} · ${x.prior_pair?'采集器曾请求此对':'未见采集器请求此对'}</h3>
    <p>${esc(({deferred:'满队时普通新方向暂缓。',transient:'新模板可临时参加排序，不写入原队列。',queued:'这一方向与规则版本在队列中。'})[x.stage])}无法推断是否实际选中。未补查澄清，未取盘口。</p>
    ${x.previous?.length?`<p>事件 ID 与早期实验 ${esc(x.previous.join('、'))} 重合。其他门槛的价格不能沿用。</p>`:''}
    ${x.focus?`<p>同一来源，跨事件规则短语 ${esc(x.shared.join('、'))}。仅为阅读线索。</p>`:''}
    <details><summary>输入指纹与两腿时间</summary><pre class="rule">${esc(x.snapshot)}</pre>
      <p>A · ${stamp(x.a._fetched_at,{year:true})}　B · ${stamp(x.b._fetched_at,{year:true})}</p></details>
    </section>`;
}

function prerequisiteDetail(x){
  const p=x.condition;
  if(!p||x.retrieval!=='prerequisite')return '';
  const flags={
    earlier_end:'B 的截止日更早。若 A 限期内的首次发行落在 B 截止之后，B 可能不满足。',
    later_start:'B 只接受其创建后的发行。先核实较早时段的发行历史。',
    grace_period:'A 的条款提及 30 个日历日。需核实是否允许截止前定价、截止后才公开交易。',
    policy_difference:'两份合约的例外政策不同，需要分别核查。'
  };
  return `<section id="prerequisiteNote" class="researchnote">
    <small>跨事件前置条件 · 待独立核查</small><h3>${esc(p.label)}</h3>
    <p>A · ${esc(x.a.question)}<br>B · ${esc(x.b.question)}</p>
    <p>${p.end_a&&p.end_b?'规则中的截止日（美东） A '+esc(p.end_a)+' / B '+esc(p.end_b)+'。':''}</p>
    ${p.flags.map(k=>`<p>${esc(flags[k]||k)}</p>`).join('')}
    <p><b>反例检查</b> · ${esc(p.check)} 这是待验证的假设，未确认现实中发生过。</p>
    <small>${p.outside_retrieval?'同批常规检索未返回这个方向':'同批常规检索也找到了这个方向'} · ${p.member_overlap.length?'入档前已有相关事件 ID':'入档前未见相同事件 ID'}<br>
    按入档时的本地记录比较，不能据此认定为独立新事件。尚未证明，未请求行情。</small></section>`;
}

async function openDeadlineWindows(){
  sheet('<h2>截止日核查</h2><div id="deadlineView" aria-live="polite">正在比对本机合格市场的正文和时区…</div>');
  const box=$('#deadlineView');
  const labels={read_terms:'核查附加条款',history_needed:'补查早期区间',nested_time_only:'仅时间窗包含',
    date_mismatch:'日期或时区待查',different_subject:'标题替换不一致',policy_mismatch:'其他条款不同',unknown_start:'起点未知',unknown_policy:'结算政策缺失'};
  try{
    const d=await api('/api/research/deadline-windows?mode=live');
    if(!box.isConnected)return;
    const name=r=>labels[r.state]||'未知';
    const text=r=>[r.event,r.a,r.b,d.markets[r.a].question,d.markets[r.b].question].join(' ').toLowerCase();
    const inspect=r=>r.reverse_counterexample_payout===0;
    const leads=d.rows.filter(inspect);
    const distinct=rows=>new Set(rows.map(r=>r.event)).size;
    const seen=r=>Object.keys(r.nominations).length>0;
    const archived=record=>Object.entries(record).map(([state,n])=>(explorerStatus[state]||state)+' × '+n).join('、')||'未见';
    box.innerHTML=`<button id="deadlinesBack" class="link">返回候选档案</button>
      <p>本机留存 · 读取于 ${stamp(d.read_at,{year:true})}。共 ${number(d.total)} 份，入库时合格 ${number(d.eligible)} 份，其中 ${number(d.skipped)} 份缺少可用正文或唯一事件等依据。</p>
      <p>按两类美东截止短语检索，命中片段仍需核对上下文。同一事件、正文完全相同、截止字段不同的有 ${number(d.rows.length)} 对，涉及 ${number(d.events)} 个事件编号。不同编号可能对应同一个经济事实。</p>
      <p>日期、标题与例外等初筛后，${number(leads.length)} 个方向待查，涉及 ${number(distinct(leads))} 个事件编号，其中 ${number(leads.filter(seen).length)} 个方向出现在离线提名。按编号比对，不继承提名结论。此处不授予证明或取价资格。</p>
      <div class="actions">
      <input type="search" id="deadlineSearch" aria-label="查找截止日方向" placeholder="标题、市场或事件 ID" maxlength="100">
      <select id="deadlineGate" aria-label="时间与条件"><option value="screen">初筛后待查</option><option value="">全部市场对</option>
      ${Object.entries(d.states).map(([k,n])=>`<option value="${esc(k)}">${esc(labels[k]||k)} · ${number(n)}</option>`).join('')}</select>
      <label><input type="checkbox" id="deadlineFresh"> 同向未见提名</label></div>
      <div class="actions"><label><input type="checkbox" checked id="eventPriority"> 优先不同事件</label>
      <small id="deadlineCount"></small></div><div id="deadlineList"></div>
      <div class="actions"><button id="deadlinePrev">上一页</button><span id="deadlinePage"></span><button id="deadlineNext">下一页</button></div>
      <section id="deadlineDetail"></section>`;
    const el=k=>box.querySelector('#'+k),list=el('deadlineList'),detail=el('deadlineDetail'),gate=el('deadlineGate');
    el('deadlinesBack').onclick=()=>openResearchExplorer('candidates');
    function show(r){
      const [a,b]=[d.markets[r.a],d.markets[r.b]];
      const extra=r.gap?`<p>假如符合条件的事件仅发生在 A 独有的早期区间，买入 A 否和 B 是的支付为 0。请核查该区间的官方历史及边界。尚未证明发生或未发生。</p>
        <p>待核查区间（按原记录时区）<br>${esc(r.gap[0])} 至 ${esc(r.gap[1])}</p>`:
        r.state==='nested_time_only'?'<p>按创建时刻起算，A 的时间窗落在 B 内。仍需核对事件定义、例外、来源与澄清。</p>':
        r.state==='read_terms'?'<p>未识别明确的创建日起算条款。请核对实际起点、法律生效或公告条件及截止日后的更正。</p>':
        '<p>暂不推断时间包含。'+esc((r.changed||[]).join('、'))+'</p>';
      detail.innerHTML=`<h3>${esc(name(r))} · 事件 ${esc(r.event)}</h3>
        <p>A · ${esc(a.question)}<br>B · ${esc(b.question)}</p>
        <p>离线提名 A → B · ${esc(archived(r.nominations))}　B → A · ${esc(archived(r.opposite))}</p>
        ${extra}${officeQuestions(r.office)}${inspect(r)&&!r.office?'<p>反向假设检验 · 若 A 否、B 是，例如事件只在两截止日之间生效，则买入 B 否和 A 是每组支付 0 美元。此情景是否可能仍需查规则。</p>':''}
        <div class="tablewrap"><table><thead><tr><th>市场</th><th>原截止时间</th><th>回退条款</th></tr></thead>
        <tbody>${[a,b].map(m=>`<tr><td>${esc(m.id)}</td><td>${esc(m.endDate||'未知')}</td><td>${esc(m.fallbackResolutionType||'未知')}</td></tr>`).join('')}</tbody></table></div>
        ${state.actions?.workbench&&inspect(r)?'<button id="deadlineBench" class="link">带入研究台核查当前规则</button>':''}
        ${renderResearchRules(a)}${renderResearchRules(b)}`;
      if(el('deadlineBench'))el('deadlineBench').onclick=()=>{
        for(const m of [a,b])benchMarketNames.set(m.id,m.question);
        openWorkbench(r.a,r.b,null,r);
      };
      detail.scrollIntoView({block:'start'});
    }
    let page=0;
    function draw(){
      detail.replaceChildren();
      const q=el('deadlineSearch').value.trim().toLowerCase();
      let rows=d.rows.filter(r=>(!q||text(r).includes(q))&&(!el('deadlineFresh').checked||!seen(r))&&
        (gate.value==='screen'?inspect(r):!gate.value||gate.value===r.state));
      if(el('eventPriority').checked){
        const events=new Set(),first=[],rest=[];
        for(const r of rows){
          (events.has(r.event)?rest:first).push(r);
          events.add(r.event);
        }
        rows=first.concat(rest);
      }
      const subset=rows.slice(page*12,page*12+12);
      el('deadlineCount').textContent=number(rows.length)+' 对 · 本页 '+number(distinct(subset))+' 个事件编号';
      el('deadlinePage').textContent=rows.length?(page+1)+' / '+Math.ceil(rows.length/12):'没有结果';
      el('deadlinePrev').disabled=!page;
      el('deadlineNext').disabled=(page+1)*12>=rows.length;
      list.innerHTML=!subset.length?'<p>未找到符合筛选条件的市场对。</p>':`<div class="tablewrap"><table><tbody>
        ${subset.map(r=>`<tr><td><button class="link" data-dates="${esc(r.a+'-'+r.b)}">${esc(d.markets[r.a].question)}<br>${esc(d.markets[r.b].question)}</button></td>
        <td>${esc(name(r))}<br><small>${esc(r.event)}</small></td></tr>`).join('')}</tbody></table></div>`;
      list.querySelectorAll('[data-dates]').forEach((button,i)=>button.onclick=()=>show(subset[i]));
    }
    el('deadlinePrev').onclick=()=>{page--;draw();};
    el('deadlineNext').onclick=()=>{page++;draw();};
    for(const field of [gate,el('deadlineFresh'),el('deadlineSearch'),el('eventPriority')])field.oninput=()=>{page=0;draw();};
    draw();
  }catch(error){
    if(box.isConnected)box.textContent='截止日对照不可用 · '+workbenchReason(error.message);
  }
}

async function openDomainStudy(){
  sheet('<h2>六领域选样对照</h2><div id="domainStudy" aria-live="polite">正在校对留存的两腿版本…</div>');
  const body=$('#domainStudy');
  try{
    const d=await api('/api/research/domain-outcomes?mode=live');
    if(!body.isConnected)return;
    const f=d.funnel,arms=d.arms;
    const names={ordinary:'原顺序',portfolio:'分领域选样'};
    const topic=k=>({economy:'经济',tech:'科技',science:'科学',unknown:'分类未决'}[k]||labelTopic(k));
    const available=d.rows.filter(r=>r.markets).length;
    const stages=Object.entries(d.by_tag).map(([k,t])=>[topic(k),{outside_topic:0,...t}]);
    const groups=Object.entries(arms).map(([k,t])=>[names[k],t]);
    body.innerHTML=`<small>历史真实样本 · ${stamp(d.at,{year:true})} 台北 · 本机版本核对 ${stamp(d.read_at)}</small>
      <p>从六个官方标签各取两页，去重后 ${number(f.retained)} 份。Negative Risk 为是 ${number(f.negative_risk)} 份，状态未知 ${number(f.negative_risk_unknown)} 份，流动性不足 ${number(f.below_liquidity_filter)} 份。</p>
      <p>合格 ${number(f.eligible)} 份，另排除 ${number(f.outside_topic)} 份按标题归为加密的市场。进入检索的 ${number(f.searched)} 份中，${number(f.unlabeled_searched)} 份无法按标题分类。</p>
      <details id="domainTags"><summary>各标签在哪一步被排除？</summary>
        ${coverageTable(stages,[['结构或未知','negative_risk_or_unknown_unsupported'],['流动性','below_liquidity_filter'],['范围外','outside_topic'],['检索','searched']],'官方标签')}
        <small>同一市场可有多个标签，各行不能直接相加。这里只统计这批样本。</small>
      </details>
      <h3>同样的审核名额，能看到多少不同的对象？</h3>
      ${coverageTable(groups,[['名额','slots'],['事件组','groups'],['归并后','subjects'],['领域','topics'],['待核查','unknown']],'顺序')}
      <p>先排除已研究的事件编号。再把同一年度美国国债日收益率曲线的不同期限合并统计。其余沿用事件组，仍可能重复。原顺序有 4 个名额落在同一条已研究的曲线上。两种选样都覆盖 5 个可识别领域，依据是标题或双方的共同标签。</p>
      <p>两组均未取价，可定价数量未知。原始记录均待审，离线模板复算未能确认或否定这些方向，且缺独立澄清回执。</p>
      <div class="actions"><select id="domainArm" aria-label="对照组">
        <option value="">全部方向</option><option value="new">仅分领域选入</option><option value="lost">仅原顺序选入</option><option value="both">双方都选入</option>
      </select><select id="domainTopic" aria-label="领域"><option value="">所有领域</option>
        ${[...new Set(d.rows.map(r=>r.topic))].sort().map(k=>`<option value="${esc(k)}">${esc(topic(k))}</option>`).join('')}
      </select></div>
      <p>去重方向 ${number(d.rows.length)} 对 · 本机两腿原版齐全 ${number(available)} 对</p>
      <div id="domainList"></div><section id="domainDetail"></section>
      <details><summary>历史样本指纹</summary><pre class="rule">${esc(d.source)}</pre></details>`;
    const arm=body.querySelector('#domainArm'),category=body.querySelector('#domainTopic');
    const list=body.querySelector('#domainList'),detail=body.querySelector('#domainDetail');
    const membership=r=>r.slots.ordinary?(r.slots.portfolio?'both':'lost'):'new';
    function show(r){
      const labels={missing:'未留存',different:'版本或时间不匹配',exact:'原版相符'};
      detail.innerHTML=`<h3>${esc(r.a)} → ${esc(r.b)}</h3>
        <p>${r.known?'命中此前已见的国债曲线。同源不能推出不同期限同步触及。':'未命中已标记的国债曲线，仍需核实经济独立性。'}</p>
        <p>事件 ID ${esc(r.events.join('、'))} · ${esc(topic(r.topic))} · ${r.basis==='confirmed_topic_tag'?'共同官方标签':r.basis==='title_bucket'?'标题归类':'领域未确定'}</p>
        <p>超出现有精确规则模板。未验证、未取价。A ${labels[r.states[0]]} · B ${labels[r.states[1]]}</p>
        ${r.markets?(state.actions?.workbench?'<button class="link" id="domainBench">带入研究台核查当前规则</button>':'')+
          r.markets.map(renderResearchRules).join(''):'<p>本机缺少对应时间及版本的双腿原文，无法复核，未代入较晚规则。</p>'}`;
      const send=detail.querySelector('#domainBench');
      if(send)send.onclick=()=>{
        for(const m of r.markets)benchMarketNames.set(m.id,m.question);
        openWorkbench(r.a,r.b);
      };
      detail.scrollIntoView({block:'start'});
    }
    function draw(){
      detail.replaceChildren();
      const rows=d.rows.filter(r=>(!arm.value||membership(r)===arm.value)&&(!category.value||category.value===r.topic));
      list.innerHTML=rows.length?`<div class="tablewrap"><table><thead><tr><th>方向 · 点击查看两腿</th><th>原顺序</th><th>分领域</th></tr></thead>
        <tbody>${rows.map(r=>`<tr><td><button class="link" data-domain="${esc(r.a)}">A · ${esc(r.markets?.[0].question||r.a)}<br>B · ${esc(r.markets?.[1].question||r.b)}</button><br><small>${esc(topic(r.topic))}</small></td>
        <td>${r.slots.ordinary||'—'}</td><td>${r.slots.portfolio||'—'}</td></tr>`).join('')}</tbody></table></div>`:'<p>这组筛选没有对应方向。</p>';
      list.querySelectorAll('[data-domain]').forEach((button,i)=>button.onclick=()=>show(rows[i]));
    }
    arm.onchange=category.onchange=draw;
    draw();
  }catch(error){
    if(body.isConnected)body.textContent='无法核对选样证据 · '+actionMessage(error);
  }
}

function renderResearchRules(m){
  return m?`<details open><summary>${esc(m.question||m.id)} · ${esc(m.id)}</summary>
    <p>结算来源字段 ${esc(m.resolutionSource||'未填写，请参阅完整规则')} · 抓取 ${stamp(m._fetched_at)} · 目录截止 ${stamp(m.endDate,{year:true})}（台北）</p>
    <pre class="rule">${esc(m.description||'没有留存完整规则。')}</pre></details>`:'<p>冻结规则不可用。</p>';
}

const poolLabels={absent:'两腿均未留存',partial:'只留存一腿',changed:'规则版本有变',unknown:'依据不足',fresh:'两腿目录在时限内',stale:'目录超时',invalid:'提名与原件不符'};
function nominationSummary(result){
  if(result.scope!=='offline_nominations')return '';
  const f=result.frontier,rows=result.rows,first=rows[0]?.tracking;
  const counts=new Map();
  for(const row of rows){
    const key=row.tracking?.state||'unknown';
    counts.set(key,(counts.get(key)||0)+1);
  }
  return `<section class="pool-summary" id="nominationSummary">
    ${f?`<strong>最近一批 · ${number(f.size)} 个事件组标签</strong>
      <small>提名于 ${stamp(f.at,{year:true})} 台北 · ${esc(f.source_run)}</small>`:''}
    ${first?`<div class="pool-counts">${Array.from(counts,([s,n])=>`<button type="button" aria-pressed="false" data-count="${esc(s)}">${esc(poolLabels[s])} <b>${number(n)}</b></button>`).join('')}</div>
      <small>点击筛选本页 ${number(rows.length)} 条，再点取消 · ${stamp(first.checked_at)} 台北读取滚动目录。目录时限 ${first.ttl==null?'未知':number(first.ttl)+' 秒'}，不代表盘口或逻辑验证结果。</small>`:''}
  </section>`;
}
const archivedClockLabel={
  order_conflict:'标题与目录的截止顺序相反', insufficient_dates:'截止日期依据不足',
  reverse_order:'原提名中 A 截止更晚', date_mismatch:'截止日期或时区需复核',
  history_needed:'缺少早期观察记录', nested_time_only:'只确认时间范围包含',
  policy_mismatch:'结算条款不同', unknown_start:'观察起点未知', unknown_policy:'结算条款不全',
  different_event:'不同事件，需另查条件', different_subject:'标题主体待核对',
  different_body:'两份规则正文不同', read_terms:'还需核查附加条款'
};
function archivedClockPanel(d){
  if(!d)return '';
  const ordering=x=>({earlier:'A 早于 B',later:'A 晚于 B',equal:'同时截止'})[x]||'未知';
  const conflict=d.state==='order_conflict';
  return `<section id="archivedClock" class="pool-summary" data-clock-state="${esc(d.state)}">
    <strong>${esc(archivedClockLabel[d.state]||'日期待查')}</strong>
    <p>按标题 · ${ordering(d.title_order)}　按目录 · ${ordering(d.catalog_order)}</p>
    ${d.legs.map((leg,i)=>`<div data-clock-leg="${i?'B':'A'}">
      <b>${i?'B':'A'} · ${esc(leg.id)}</b>　标题 ${esc(leg.title_date||'未知')}　分组 ${esc(leg.group||'未知')}
      <small>目录截止（美东） ${esc(leg.catalog_et||'未知')}</small>
    </div>`).join('')}
    ${d.gap?`<p>需补查的历史区间（原时间） ${esc(d.gap[0])} 至 ${esc(d.gap[1])}</p>`:''}
    <p>${conflict?'请先核对官方截止日及澄清。不得按目录顺序推断蕴含方向。':'日期比较只用于核查线索，尚未证明事件包含。'} 保留提名原序，未取价。</p>
  </section>`;
}
function nominationPanel(record){
  const data=record.tracking;
  if(!data)return '';
  if(data.state==='invalid')return '<p role="alert">存档的规则摘要或市场顺序不符，已停用带入研究台。请先核对提名原件。</p>';
  const presence={retained:'池内留存',seen_only:'曾见，已移出',not_indexed:'索引未见',unknown:'留存未知'};
  const version={match:'规则摘要一致',changed:'规则摘要已变',unknown:'版本未知'};
  const clock={fresh:'时限内',stale:'超时',unknown:'时效未知'};
  const age=s=>s==null?'未知':s<60?number(Math.floor(s))+' 秒':s<3600?number(Math.floor(s/60))+' 分钟':number(Math.floor(s/3600))+' 小时';
  const when=t=>t?stamp(t,{year:true}):'时间未知';
  const history=data.pair_recorded==null?'未知':data.pair_recorded?'有请求记录':'未见请求';
  const q=data.queue==null?'未知':data.queue==='absent'?'未见匹配记录':explorerStatus[data.queue]||data.queue;
  return `<section class="nomination-tracking" id="nominationPool" data-state="${esc(data.state)}">
    <div class="pool-heading"><strong>${esc(poolLabels[data.state])}</strong><small>滚动目录 · ${when(data.checked_at)} 台北</small></div>
    <div class="pool-grid">${data.legs.map((l,i)=>`<div data-leg="${i?'B':'A'}" data-mid="${esc(l.id)}">
      <strong>${i?'B':'A'} · ${esc(l.id)}</strong><span>${esc(presence[l.presence])}</span>
      <p>${esc(i?record.b.question:record.a.question)}</p>
      <small>提名时的目录记录</small>${when(l.archive_at)}<small>距提名 ${age(l.archive_age)}</small>
      <small>本次读取的池内记录</small>${l.presence==='retained'?when(l.pool_at):esc(presence[l.presence])}
      <small>${l.presence==='retained'?age(l.pool_age)+' · '+clock[l.clock]+' · ':''}${version[l.version]}</small>
    </div>`).join('')}</div>
    <p>同方向同版本队列 · ${esc(q)}<br>本机采集器取价索引 · ${history}（不分方向和版本，不含研究台和其他实验）</p>
    <small>采集轮次 ${esc(data.run||'未知')} · 目录时限 ${data.ttl==null?'未知':number(data.ttl)+' 秒'}。刷新目录不会请求盘口。规则摘要不覆盖全部例外，仍需核对当前规则。</small>
    <button type="button" class="link" id="poolReload">重读两腿状态</button>
    <details><summary>提名编号与时间</summary>${esc(record.id)}<br>${when(record.last_review)} 台北</details>
  </section>`;
}
const closePeriods={day_week:'指定日与周末交易日',day:'指定日',etf:'ETF 指定日',week:'当周最后交易日',month:'当月最后交易日'};
const seenEvent=v=>v==null?'提名未知':v?'提名中已见':'本地提名未见';
function equitySummary(r){
  if(r.scope!=='equity')return '';
  const t=r.study;
  if(t.view==='periods'){
    const p=t.periods;
    const names={ambiguous:'同类事件不唯一',different_close:'来源或截止不同',identity:'两腿身份冲突',disjoint_snapshots:'取样时另一腿尚未开始'};
    const excluded=Object.entries(p.excluded).map(([k,v])=>esc(names[k]||k)+' '+number(v)).join(' · ');
    return `<section id="equitySummary" class="pool-summary">
      <strong>跨事件 · 指定日与当周最后交易日</strong>
      <p>全样本 ${number(p.count)} 对待审 · ${number(p.equal)} 对门槛相同 · ${number(p.overlap)} 对与同事件列表的标的和日期重合</p>
      <p>同一报价源、相同目录截止时刻。能否使用同一收盘价仍待查证。未计作独立事件，未取新行情。</p>
      <button type="button" id="switchPeriods" class="link">返回同事件候选</button>
      <details><summary>范围与筛选</summary>
        <p>同一留存样本 ${number(t.markets)} 份，入库时合格 ${number(t.eligible)} 份。沿用完整规则核查，只比较指定日与当周最后交易日。每个标的和美东截止日只留门槛最接近的一对，允许单一合格合约参与。</p>
        <p>仅比较两边均已开始后的快照。合约开始时间不同 ${number(p.start_mismatch)} 对 · 已过目录截止 ${number(t.past)} 对。${excluded?'另排除 '+excluded+'。':''}</p>
        <small>采集 ${stamp(t.first_seen,{year:true})} 至 ${stamp(t.last_seen,{year:true})} · 台北</small></details>
    </section>`;
  }
  const reasons={policy:'规则版本或回退不支持',single:'同组只剩一份',conflicting_group:'分组或份额冲突',
    identity:'身份不符',event_context:'事件信息不同',rule_text:'正文未识别',extra_context:'附加条款',title_date:'标题日期不符',rule_date:'规则日期不符',
    threshold:'门槛不符',issuer:'未支持的标的',clocks:'时间待核',incomplete:'缺少字段',state:'入库状态待核'};
  const metrics=[[t.markets,'目录合约'],[t.eligible,'入库时合格'],[t.representatives,'待审代表对'],[t.symbols,'不同标的']];
  return `<section id="equitySummary" class="pool-summary">
    <strong>美股与 ETF · 收盘价门槛</strong>
    <div class="close-counts">${metrics.map(([num,name])=>`<div><b>${number(num)}</b>${name}</div>`).join('')}</div>
    <p>全样本 · ${number(t.events)} 个目录事件 ID。代表对中 ${displayCount(t.archived_events)} 个事件在离线提名中已见，${number(t.past)} 对已过目录截止。未取新行情。</p>
    ${t.periods?`<button type="button" class="link" id="switchPeriods">比较指定日与周线 · 另有 ${number(t.periods.count)} 对跨事件线索 →</button>
    <p>合约开始时间不同 ${number(t.start_mismatch)} 对。实际交易日与拆股口径尚未核验。</p>`:''}
    <details><summary>筛选依据与排除原因</summary>
    <p>只读留存目录中标题含 “above $” 且来源为 Pyth 美股美元报价的市场。原分类未知 ${number(t.old_unknown)} 份。入库标签不代表当前仍合格。</p>
    <p>${Object.entries(t.exclusions).map(([k,v])=>esc(reasons[k]||gateNames[k]||k)+' '+number(v)).join(' · ')||'无排除'}。另有 ${number(t.other_levels)} 份未选为代表。</p>
    <p>在同事件、同观察期和同一版完整条款内，选相邻门槛差最小的一对。并列时先取较低门槛。相同标的和美东目录截止日仅留一对。事件 ID、不同期限均不保证经济独立。</p>
    <small>原记录采集 ${t.first_seen?stamp(t.first_seen,{year:true})+' 至 '+stamp(t.last_seen,{year:true}):'未知'} · 读取 ${stamp(t.checked_at)}（台北）</small></details>
    </section>`;
}
function periodGap(seconds){
  if(!Number.isFinite(seconds)||seconds<0)return '未知';
  return seconds>=3600?'约 '+duration(seconds):number(seconds)+' 秒';
}
function equityDetail(r){
  const a=r.analysis;
  const old=a.collector_pair==null?'未知':a.collector_pair?'本地采集器有请求记录':'本地采集器索引未见';
  return `<section class="pool-summary" id="closePair">
    <strong>${esc(a.ticker)} · ${esc(closePeriods[a.kind])}收盘价</strong>
    <p>美东目录截止日 ${esc(a.day)} · ${a.different_periods?'两个事件的实际交易日待核':'事件 '+esc(a.event)+' · '+esc(seenEvent(a.event_seen))} · ${a.past?'已过目录截止':'尚未到目录截止'}</p>
    <div class="pool-grid">${[r.a,r.b].map((m,i)=>`<div><b>${i?'B':'A'} · 严格高于 $${esc(i?a.low:a.high)}</b>
      ${a.periods?`<p>${esc(closePeriods[a.periods[i]])} · 事件 ${esc(a.events[i])}</p>`:''}
      <small>市场 ${esc(m.id)} · 原分类 ${esc(labelTopic(a.categories[i]))} · ${esc(a.sources[i]==='collector_pool'?'滚动目录':a.sources[i])}</small></div>`).join('')}</div>
    ${a.periods?`<div id="periodEvidence">
      <p>两腿开始时间相差 ${periodGap(a.start_gap_seconds)}，目录取样相差 ${periodGap(a.observation_gap_seconds)}。实际交易日待核。</p>
      <details ${a.different_periods?'open':''}><summary>两份规则如何选日、回退与调整</summary>
        ${a.periods.map((kind,i)=>`<p><b>${i?'B':'A'} · ${esc(closePeriods[kind])}</b> · ${a.shortened_explicit[i]?'提前收市取该交易时段最后一分钟。':'按指定日期，非交易日平分。未明列提前收市处理。'}<br>
          <small>开始 ${stamp(a.starts[i],{year:true})} · 留存 ${stamp(a.observed[i],{year:true})}（台北）</small></p>`).join('')}
        <p>常规收盘看 Pyth 最后一根一分钟 K 线的收盘价。该值缺失时先取时段内最后有效价。若全天因技术故障无有效价，再取主交易所官方收盘价。整段未交易则平分。</p>
        <p>两腿都要求按拆股调整目标价。${a.start_gap_seconds>0?'需核查较早合约开始后、另一份开始前，是否有仅影响一边的公司行动。':'需核查公司行动及调整比例。'}还需核对交易日历和最新澄清。</p>
      </details></div>`:''}
    <p>假设两份规则取同一个未舍入的收盘价，且拆股调整一致。${a.equal_targets?'门槛相同，两腿比较结果一致。':'超过高门槛就一定超过低门槛。'}等于门槛时该腿判否。</p>
    <div class="tablewrap"><table aria-label="假设场景下每组结算额"><thead><tr><th>假设收盘价</th><th>NO(A) + YES(B)</th><th>NO(B) + YES(A)</th></tr></thead>
    <tbody>${(a.equal_targets?[[a.low,a.at_low]]:[[a.low,a.at_low],[a.high,a.at_high]]).map(([price,x])=>`<tr><td>$${esc(price)}</td><td>$${x.forward}</td><td>$${x.reverse}</td></tr>`).join('')}</tbody></table></div>
    ${a.equal_targets?'<p>同一收盘价下，两个方向均支付 $1。</p>':`<p>反例 · 收盘恰为 $${esc(a.high)} 时，低门槛成立而高门槛不成立，反向组合支付 $0。</p>`}
    ${a.separate_close?`<p id="separateClose">压力情景 · 如果两腿最终引用不同收盘价，例如 A 取 $${esc(a.separate_close.a)}、B 取 $${esc(a.separate_close.b)}，A 成立而 B 不成立，正向支付 $${number(a.separate_close.forward)}。这是条件假设，未观察到该结算。</p>`:''}
    <details><summary>什么会破坏推理</summary><p>需核实实际交易日、常规时段最后一分钟、数据缺失时的回退、拆股口径和两腿澄清。若两腿均按 50/50 结算，合计 $1。若只有一腿按 50/50 结算而另一腿买入方向失利，合计仅 $0.50。这是风险情景。</p></details>
    <small>支付示例按每腿一份，不含买价和费用。该对${esc(old)}。当前规则待审核，定价未知。带入研究台只传市场编号，不授予取价资格。</small>
  </section>`;
}

function researchRecord(body, result, type, back, picker) {
  const rules=renderResearchRules;
  const returnButton='<button class="link" id="researchBack">返回列表</button>';
  if(result.scope==='equity'){
    body.innerHTML=returnButton+equityDetail(result)+
      (state.actions?.workbench?'<button class="link" id="benchCandidate">带入双腿研究台</button>':'')+
      rules(result.a)+rules(result.b);
    const go=body.querySelector('#benchCandidate');
    if(go)go.onclick=()=>{
      for(const m of [result.a,result.b])benchMarketNames.set(String(m.id),m.question);
      openWorkbench(result.a.id,result.b.id);
      $('#benchForm')?.insertAdjacentHTML('beforebegin','<p id="equityOrigin">已带入收盘价线索 · 尚未审核。完整规则与市场状态须重新核对。当前模板可能无法出具证明。</p>');
    };
  }else if(type==='markets'){
    body.innerHTML=returnButton+`<h3>${esc(result.title)}</h3>
      <p>市场 ID ${esc(result.id)} · 事件 ID ${esc(result.events.join('、')||'未知')} · ${esc(labelTopic(result.category))}</p>
      <p>${esc(explorerStatus[result.status]||gateNames[result.status]||result.status)} · 流动性 ${displayCount(result.liquidity)} ·
        活跃 ${result.active==null?'未知':result.active?'是':'否'} · 关闭 ${result.closed==null?'未知':result.closed?'是':'否'} ·
        Negative Risk ${result.neg_risk==null?'未知':result.neg_risk?'是':'否'}</p>
      <p>目录观察 ${stamp(result.seen)} · 上游更新 ${stamp(result.market_updated)} · 来源 ${result.origin==='discovery_pool'?'广域采集池 · 未重验':esc(result.origin)}</p>`
      +'<button id="researchRelated" class="link">查找该合约的已记录候选</button>'
      +(result.truncated?'<p>仅检查同一目录内前 32 条匹配标题。</p>':'')
      +(result.compound?'<section id="componentStudy"></section>':'')
      +(result.boundary?'<section id="ruleBoundaries" class="smallcopy"></section>':'')+rules(result.rules);
    if(result.compound)showComponents(body.querySelector('#componentStudy'),result,!picker&&state.actions?.workbench,rules);
    if(result.boundary)showBoundaries(body.querySelector('#ruleBoundaries'),result,!picker&&state.actions?.workbench,rules);
    if(picker){
      body.querySelector('#researchRelated').replaceWith(Object.assign(document.createElement('button'),{
        type:'button',id:'benchPickMarket',className:'link',textContent:'选择为市场 '+picker.side,
        onclick:()=>picker.choose(result)}));
    }else if(state.actions?.workbench){
      body.querySelector('#researchRelated').insertAdjacentHTML('afterend','<button id="benchSetA" class="link">设为市场 A</button><button id="benchSetB" class="link">设为市场 B</button>');
      function select(side){
        benchMarketNames.set(String(result.id),result.title);
        openWorkbench(side==='A'?result.id:benchA,side==='B'?result.id:benchB);
      }
      body.querySelector('#benchSetA').onclick=()=>select('A');
      body.querySelector('#benchSetB').onclick=()=>select('B');
    }
    if(!picker)body.querySelector('#researchRelated').onclick=()=>openResearchExplorer('candidates',result.id);
  }else{
    const triage=result.developer_triage;
    const clauseLead=result.retrieval==='outcome_clause_bridge';
    body.innerHTML=returnButton+(result.scope==='admission'?`<h3>${esc(triage?.label||'历史方向复算')}</h3><p>${esc(result.a.id)} → ${esc(result.b.id)} · 事件分组 ${esc(result.family.replace(/^events:/,''))}</p>`:`<h3>候选关系</h3><p>${result.tracking&&result.tracking.state!=='invalid'?esc(result.a.id)+' → '+esc(result.b.id):esc(result.id)} · ${esc(result.retrieval==='threshold_review_frontier'?'门槛候选':result.retrieval==='prerequisite'?'前置条件':clauseLead?'结算条款线索':result.challenge?'同正文 · '+(ruleChallengeNames[result.challenge]||'待核查'):result.retrieval==='cross_event_deadline_review_frontier'?'跨事件 ID 的截止日期候选':result.retrieval==='deadline_review_frontier'?'截止日期候选':result.retrieval)} · ${esc(result.family)}</p>`)+`
      ${result.tracking?.state==='invalid'?'':archivedClockPanel(result.deadline)}
      ${nominationPanel(result)}
      ${result.scope==='admission'?admissionDetail(result):prerequisiteDetail(result)}
      ${result.archive_sources?.length?`<p>归档来源 ${esc(result.archive_sources.map(s=>s.label).join('、'))}</p>`:''}
      ${result.topic_source?`<p>研究分类 ${esc(labelTopic(result.category))} ·
        ${esc(({prerequisite_rules:'依据主体与结算条件检索，未独立验证',developer_frozen_rule_triage:'开发侧按冻结规则分类，未获独立确认',title_bucket:'两份标题的分类一致',confirmed_topic_tag:'两份合约共同的已核对官方标签',unclassified:'主题依据不足或有多个标签'})[result.topic_source]||result.topic_source)}</p>`:''}
      ${result.portfolio_subject?.startsWith('us_treasury_daily_curve:')?`<p>研究分组 美国国债日度收益率曲线 · ${esc(result.portfolio_subject.split(':')[1])}。分组用于安排审核名额。</p>`:''}
      ${clauseLead&&result.shared_phrases?.length?`<p id="sharedOutcomePhrases">两份标题没有共同实词。正式结算条款共同片段 ${esc(result.shared_phrases.join('、'))}。</p>`:''}
      ${triage?`<details id="clauseTriage" open><summary>冻结规则核查 · 待独立复审</summary>
        <p>${esc(triage.finding)}</p>
        ${result.scope==='admission'?'<p>以下为规则层面的假设，未核实历史行情或实际发生情况。分别买入前件 NO 与后件 YES。</p>':''}
        ${result.challenge?`<p>核查于 ${stamp(triage.observed_at)}。仅检查 A → B。${triage.witnesses.length?'下述情景为假设，未核对历史是否仍允许该结果。':'尚无已核实的蕴含关系。'}</p>`:''}
        ${triage.witnesses.map(w=>`<p>假设 ${esc(w.antecedent)} 成立，${esc(w.consequent)} 不成立。${esc(w.scenario)}
          按正常二元结算，每对支付 ${displayCount(w.paired_payout)} 美元。</p>`).join('')}
        <p>待核查 ${esc(triage.open_question)}</p></details>`:''}
      ${result.official_tags?.length?`<p>已核对的 Polymarket 标签 ${result.official_tags.map(tag=>'#'+esc(tag)).join('、')}</p>`:''}
      <p>${result.scope==='admission'?'确定性复算':'规则审核'} ${esc(explorerStatus[result.status]||result.status)} · ${esc(({outside_supported_exact_rule_templates:'当前确定性证明模板未覆盖',exception_policies_differ:'例外政策不同',retained_rules_require_current_refresh:'留存规则需重新核对',shared_rule_threshold_candidate:'同事件的门槛候选，方向待审核',deadline_order_conflict:'日期顺序冲突，方向待审核',shared_rule_deadline_candidate:result.deadline?.state==='order_conflict'?'存档提名，日期顺序冲突':'同事件的早截止与晚截止，方向待审核',shared_rule_cross_event_deadline_candidate:'两个事件 ID 的规则接近，须核对观察区间及方向',archived_clause_lead_requires_current_rule_review:'冻结规则仅用于发现线索，当前规则和两个方向均须核查'})[result.reason]||result.reason||'未记录')} ${result.scope==='admission'?'':'· '+stamp(result.last_review)}</p>
      <p>取价 ${result.last_request?'最后记录 '+stamp(result.last_request.at)+' · '+esc(result.last_request.stage||'状态未知'):
        result.scope==='admission'?'历史复算不提供现价':result.scope==='offline_nominations'?'离线探索未请求盘口':'未留存请求记录'}。该记录不足以确认现在可成交。</p>
      ${result.review?`<details><summary>冻结审查依据与反例</summary><pre class="rule">${esc(JSON.stringify(result.review,null,2))}</pre></details>`:''}
      ${state.actions?.workbench&&result.a&&result.b&&result.tracking?.state!=='invalid'?'<button class="link" id="benchCandidate">带入双腿研究台</button>':''}
      ${rules(result.a)}${rules(result.b)}`;
    if(body.querySelector('#benchCandidate'))body.querySelector('#benchCandidate').onclick=()=>{
      for(const m of [result.a,result.b])benchMarketNames.set(String(m.id),m.question);
      openWorkbench(result.a.id,result.b.id,result.scope==='offline_nominations'?result:null);
    };
  }
  body.querySelector('#researchBack').onclick=back;
}
const queueAge={recheck:'未过截止 · 待复核',past_end:'已过目录截止',changed:'已见新规则',unknown:'依据不足',baseline:'同合约基准'};
function pendingSummary(row,state){
  if(!row)return '';
  const total=Object.values(row.counts).reduce((sum,n)=>sum+n,0);
  return `<section id="pendingSummary">
    <h3>还有多少跨市场关系值得复核？</h3>
    <p>按方向及规则版本共 ${number(total)} 条，未留存该版本的请求记录。跨市场去重后为 ${number(row.pairs)} 对，涉及 ${number(row.groups)} 个已知事件组。</p>
    <div class="actions">${[['','全部',total],...Object.keys(queueAge).map(key=>[key,queueAge[key],row.counts[key]])]
      .map(([key,title,count])=>`<button type="button" data-pending="${key}" aria-pressed="${state===key}" class="${state===key?'primary':'link'}">${title} ${number(count)}</button>`).join('')}</div>
    <p>未过截止且版本与本地最近记录一致的有 ${number(row.recheck_groups)} 个已知事件组，其中无历史取价组记录的有 ${number(row.unseen_groups)} 个。仍需核查当前规则和卖盘。</p>
    <details><summary>判断依据 · ${stamp(row.as_of)} 台北</summary>
      <p>同合约单列。跨市场先核对两个规则版本，再按更早的目录截止时间判断。缺少版本或无法判断截止时归入依据不足。事件组按采集器记录去重，未知组不计。缺少请求记录不能证明从未取价。这里的时间只描述目录，不代表实际已结算。</p>
    </details></section>`;
}

const ruleChallengeNames={different_subject:'结算主体不同',wrong_way:'方向过宽',opposite_tail:'触及方向相反',conditional_lead:'有条件线索',fallback_mismatch:'异常结算不同',measurement_unresolved:'计量待核查'};
function openResearchExplorer(type,market='',picker=null,source='collector',initialStatus=''){
  const isMarket=type==='markets';
  const title=picker?'选择市场 '+picker.side:isMarket?'市场目录':'候选档案';
  const statuses=isMarket?['eligible','excluded']:['unreviewed','proven','quote_pending','rejected','needs_review','needs_evidence','needs_human_review'];
  let page=0,sequence=0,pendingState='',stage='';
  sheet(`<h2>${title}</h2>${picker?'<button id="benchBackFromCatalog" class="link">返回双腿研究台</button>':''}<p>${isMarket?'按标题、市场 ID 或事件 ID 查询。记录仅反映入库时点。':
    market?'按市场 ID '+esc(market)+' 查找已归档候选。':'可查询采集器保存的规则队列及独立离线提名。分类依据见各条记录。'}</p>
    ${!isMarket&&!market&&state.deployment?.deadline_windows?'<button class="link" id="openDeadlines">截止日核查 · 比较同事件规则</button>':''}
    <form id="researchFilters" class="explorer-filters">
      <label>搜索 <input name="q" maxlength="100" placeholder="合约标题或 ID"></label>
      <label>领域 <select name="category"><option value="">全部</option></select></label>
      <label>状态 <select name="status"><option value="">全部</option>
         ${statuses.map(x=>`<option value="${x}">${esc(explorerStatus[x]||x)}</option>`).join('')}</select></label>
      ${isMarket?`<label>目录范围 <select name="feed"><option value="retained">独立目录 · 全部留存</option>
        <option value="latest">本次最大编号样本</option>${state.deployment?.components?'<option value="components">组合条件 · 跨事件核查</option>':''}${state.deployment?.pool_search?'<option value="pool">滚动采集池</option>':''}</select></label>`:''}
      ${isMarket||market?'':`<label>来源 <select name="source"><option value="collector">已归档队列</option><option value="offline">独立探索提名</option><option value="frontier">最近一批离线提名</option><option value="equity">美股与 ETF · 收盘门槛</option><option value="equity_periods">美股 · 指定日与周线</option>${state.deployment?.admission?'<option value="admission">满队回放 · 历史快照</option>':''}${state.deployment?.prerequisites?'<option value="prerequisites">跨事件前置条件</option>':''}${state.deployment?.queue_challenges?'<option value="challenges">同正文核查</option>':''}</select></label>`}
      <button type="submit">查询</button>
    </form><div id="researchResults" aria-live="polite"></div>`);
  const body=$('#researchResults'),form=$('#researchFilters');
  if($('#openDeadlines'))$('#openDeadlines').onclick=openDeadlineWindows;
  if(picker)$('#benchBackFromCatalog').onclick=picker.back;
  if(form.elements.source)form.elements.source.value=source;
  if(initialStatus)form.elements.status.value=initialStatus;
  if(form.elements.feed&&source==='latest')form.elements.feed.value='latest';
  async function load(){
    const current=++sequence;
    const rolling=isMarket&&form.elements.feed.value==='pool';
    const compound=isMarket&&form.elements.feed.value==='components';
    if(isMarket)for(const field of [form.elements.category,form.elements.status]){
      field.disabled=rolling||(compound&&field===form.elements.status);
      if(field.disabled)field.value='';
    }
    const query=new URLSearchParams(new FormData(form));
    query.set('mode','live');query.set('page',String(page));
    const audit=query.get('source')==='admission';
    if(!isMarket)for(const opt of form.elements.status.options){
      if(['equity','equity_periods'].includes(query.get('source'))){opt.hidden=!!opt.value&&opt.value!=='unreviewed';continue;}
      opt.hidden=audit&&['unreviewed','quote_pending','needs_human_review'].includes(opt.value);
    }
    if(audit)query.set('stage',stage);
    if(market)query.set('market',market);
    if(pendingState)query.set('pending',pendingState);
    const url='/api/research/'+type+'?'+query;
    body.textContent='正在读取…';
    try{
      const result=await api(url);
      if(current!==sequence)return;
      if(['equity','equity_periods'].includes(query.get('source')) && (result.scope!=='equity'||
          query.get('source')==='equity_periods'&&result.study?.view!=='periods')){
        body.textContent='当前版本没有收盘价候选数据。';return;
      }
      if(query.get('source')==='frontier'&&(!result.frontier?.version||result.scope!=='offline_nominations')){
        body.textContent='当前服务未提供本批提名的核查依据。';return;
      }
      if(audit&&result.scope!=='admission'){body.textContent='当前服务未提供满队回放。';return;}
      if(query.get('source')==='prerequisites'&&!result.prerequisites){body.textContent='当前服务未提供前置条件档案。';return;}
      if(query.get('source')==='challenges'&&!result.challenges){body.textContent='当前服务不支持同正文核查，请重新载入最新版本。';return;}
      if(rolling&&result.scope!=='rolling_pool'){body.textContent='当前服务未提供滚动采集池。';return;}
      const filter=form.elements.category, previous=filter.value;
      filter.innerHTML='<option value="">全部</option>'+result.categories.map(key=>`<option value="${esc(key)}">${esc(labelTopic(key))}</option>`).join('');
      filter.value=result.categories.includes(previous)?previous:'';
      if(result.total==null){
        body.textContent=rolling?'采集池未留存或缺少版本记录，数量未知。':'来源未提供可查询的候选队列。';
        return;
      }
      const lines=result.rows.map(row=>`<tr><td><button class="link" data-record="${esc(row.id)}" data-rule-version="${esc(row.version||'')}">${esc(isMarket?row.title:row.question_a+' → '+row.question_b)}</button>${compound?`<br><small>${number(row.clauses)} 项条件 · ${number(row.links)} 对线索</small>`:''}</td>
        <td>${esc(labelTopic(row.category))}</td><td>${esc(explorerStatus[row.status]||gateNames[row.status]||row.status)}${row.deadline?`<br><small data-date-note="${esc(row.deadline.state)}">${esc(archivedClockLabel[row.deadline.state]||'日期待查')}</small>`:''}${row.tracking?`<br><small data-pool-state="${esc(row.tracking.state)}">${esc(poolLabels[row.tracking.state])}</small>`:''}${row.pending_state?`<br><small>${esc(queueAge[row.pending_state])}</small>`:''}</td>
        <td data-kind="${esc(isMarket?'':row.kind)}">${esc(isMarket?stamp(row.seen):audit?admissionStages[row.stage]+' · '+stamp(row.at*1000):result.scope==='equity'?row.ticker+' · '+closePeriods[row.kind]+' · '+(row.kind==='day_week'?row.day:seenEvent(row.event_seen))+(row.past?' · 已过目录截止':''):row.kind==='threshold_review_frontier'?'门槛待核对':row.kind==='prerequisite'?'前置条件':row.challenge?(ruleChallengeNames[row.challenge]||'待核查'):['deadline_review_frontier','cross_event_deadline_review_frontier'].includes(row.kind)?'截止日期待核对':row.kind)}</td></tr>`).join('');
      if(compound&&result.scope!=='components'){body.textContent='当前服务无法核对组合条款，请确认后端版本。';return;}
      const scope=compound?`<p id="componentsScope">截至目录读取 ${stamp(result.counts.read_at)} · 入库时合格 ${number(result.counts.scanned)} 份，资料不足 ${number(result.counts.invalid)} 份。<br>
        识别 ${number(result.counts.parents)} 份明确列举条件的合约，${number(result.counts.matched)} 个跨事件标题匹配。支持搜索组合条件、单项标题或市场编号。仅检索全满足或任一否决条款。多期限可重复，未核实独立性。</p>`:rolling?`<p id="poolRead">广域采集池 · ${stamp(result.read_at)} 台北读取<br><small>仅本机滚动留存。翻页期间可能移出或换版，不代表活跃或可定价。此来源仅支持搜索。</small></p>`:
        isMarket&&state.deployment?.pool_search&&query.get('q')?'<button class="link" id="searchPool">在滚动采集池再查一次</button>':'';
      const pre=result.prerequisites?'<p id="prerequisiteScope">前置条件线索 · 检查 A 发生是否必须先满足 B。只读独立研究档案，未取价。</p>':'';
      body.innerHTML=(audit?admissionSummary(result,stage):'')+pre+scope+equitySummary(result)+nominationSummary(result)+pendingSummary(result.backlog,pendingState)+`${result.challenges?'<p id="challengeScope">冻结样本 · 两份规则正文相同，标题变量和异常结算条款仍需单独核对。仅供复审，未取价。</p>':''}<p>${result.scope==='newest_id_sample'?'本次最大编号样本 · ':''}${displayCount(result.total)} 条 · 第 ${page+1} 页</p>
        ${lines?'<div class="tablewrap"><table><thead><tr><th>记录</th><th>领域</th><th>状态</th><th>'+
          (isMarket?'看到时间':audit?'准入与快照时间':result.challenges?'核查线索':'发现方式或线索')+'</th></tr></thead><tbody>'+lines+'</tbody></table></div>':'<p>没有匹配的记录。</p>'}
        <div class="actions"><button id="researchPrev" ${page===0?'disabled':''}>上一页</button>
        <button id="researchNext" ${(page+1)*result.size>=result.total?'disabled':''}>下一页</button></div>`;
      const switchPeriods=body.querySelector('#switchPeriods');
      if(switchPeriods)switchPeriods.onclick=()=>{
        form.elements.source.value=result.study.view==='periods'?'equity':'equity_periods';
        form.elements.source.onchange();
      };
      body.querySelectorAll('[data-pending]').forEach(button=>button.onclick=()=>{
        pendingState=button.dataset.pending;
        page=0;
        load();
      });
      const chips=body.querySelectorAll('#nominationSummary button[data-count]');
      for(const chip of chips)chip.onclick=()=>{
        const active=chip.getAttribute('aria-pressed')!=='true';
        for(const other of chips)other.setAttribute('aria-pressed',String(active&&other===chip));
        for(const badge of body.querySelectorAll('[data-pool-state]')){
          badge.closest('tr').hidden=active&&badge.dataset.poolState!==chip.dataset.count;
        }
      };
      const more=body.querySelector('#searchPool');
      if(more)more.onclick=()=>{form.elements.feed.value='pool';page=0;load();};
      body.querySelector('#researchPrev').onclick=()=>{page--;load();};
      body.querySelector('#researchNext').onclick=()=>{page++;load();};
      body.querySelectorAll('[data-audit]').forEach(b=>b.onclick=()=>{
        stage=b.dataset.audit;page=0;load();
      });
      body.querySelectorAll('[data-record],[data-case]').forEach(b=>b.onclick=async()=>{
        const token=++sequence;
        body.textContent='正在读取原始证据…';
        try{
          const version=b.dataset.ruleVersion;
          const pin=result.frontier?.version;
          const detail=await api(url+'&id='+encodeURIComponent(b.dataset.record||b.dataset.case)+(version?'&version='+encodeURIComponent(version):'')+(pin?'&batch='+encodeURIComponent(pin):''));
          if(token!==sequence||!body.isConnected)return;
          if(result.scope==='equity'&&(detail.scope!=='equity'||detail.id!==b.dataset.record||detail.analysis?.admission!==false))throw new Error('equity_pair_changed');
          if(pin&&(pin!==detail.frontier?.version||detail.id!==b.dataset.record||!detail.tracking))throw new Error('nomination_batch_changed');
          researchRecord(body,detail,type,load,picker);
          const again=body.querySelector('#poolReload');
          if(again)again.onclick=()=>b.onclick();
        }catch(error){
          if(token!==sequence)return;
          body.innerHTML='<button class="link" id="researchBack">返回列表</button><p>'+esc(actionMessage(error))+'</p>';
          body.querySelector('#researchBack').onclick=load;
        }
      });
    }catch(error){
      if(current===sequence)body.textContent=error.message==='component_scan_limit'?actionMessage(error):error.message==='market_index_not_ready'?'目录尚未同步。':'读取失败 · '+actionMessage(error);
    }
  }
  form.onsubmit=event=>{event.preventDefault();pendingState='';page=0;load();};
  form.querySelectorAll('select').forEach(select=>select.onchange=()=>{
    if(select.name==='feed')form.elements.category.value='';
    if(select.name==='source'){
      form.elements.category.value='';form.elements.status.value='';pendingState='';stage='';
    }
    page=0;load();
  });
  load();
}
function archivedTimingStudy(body,study){
  const scope=body.querySelector('#quoteTimingScope');
  const target=body.querySelector('#quoteTimingRows');
  const render=()=>{
    const rows=study.rows.filter(row=>row.scope===scope.value).map(row=>{
      const policy=row.delay_ms===0?'即时触发':row.depth==='pinned'?'起始盘口':'最新盘口';
      return [row.delay_ms+' 毫秒 · '+policy,row];
    });
    target.innerHTML=coverageTable(rows,[['可比较时段','slots'],['定时可定价','periodic_priced'],
      ['触发可定价','policy_priced'],['新增','gained'],['漏失','lost'],['不同新增报价','distinct_gained_quote_states'],
      ['达标','policy_positive']],'决策策略');
  };
  scope.onchange=render;
  render();
}
function reviewCapacity(info){
  if(!info)return '<p id="restCapacity">原始卖盘规模未知 · 缺少可核对的双腿记录。</p>';
  const limits=info.limits.map(k=>({a:'NO(A) 深度不足',b:'YES(B) 深度不足',share_cap:'份额上限过低'})[k]);
  const cash=info.cash;
  const capital=cash?.budget_fit==null?'费用或原预算依据不足，资金占用未知。':
    '计入双腿费用和预留后需 $'+esc(cash.minimum_capital)+(cash.budget_fit?'，在原预算内。':'，超过原预算。');
  const explanation=!cash?'此记录没有可复核的金额信息。':limits.length?'共同份额不足，无法满足双腿最低份额。':
    cash.limits.length?cash.limits.map(k=>k==='a'?'NO(A)':'YES(B)').join(' 和 ')+' 达不到最低金额。':
    '同时满足两腿份额和金额至少需 '+esc(cash.first)+' 组。'+capital;
  return `<section class="smallcopy" id="restCapacity"><b>首次返回的卖盘 · 以下仅核对份额</b>
    <p>NO(A) 可见 ${esc(info.depth[0])} 份，最低 ${esc(info.minimum[0])} 份<br>
    YES(B) 可见 ${esc(info.depth[1])} 份，最低 ${esc(info.minimum[1])} 份</p>
    <p>按 ${esc(info.step)} 份递增，每腿至少 ${esc(info.required)} 份，上限 ${esc(info.cap)} 份。<b>${esc(limits.join('、')||'满足份额条件')}</b></p>
    <div id="restMoney"><b>同量买入能达到最低金额吗？</b>
    ${cash?`<p>按两腿共同深度和份额上限，最多 ${esc(cash.common)} 组。此时逐档累计，未计费。</p>
      ${cash.legs.map((l,i)=>`<div>${i?'YES(B)':'NO(A)'} · $${esc(l.available)} / 最低 $${esc(l.minimum)}</div>`).join('')}`:''}
    <p>${explanation}</p></div>
    <small>只核对原始 REST 快照的规模约束。它可能过旧或不同步，后续盘口也可能变化。此处不确认有效报价。</small></section>`;
}

function reviewDeadline(d){
  if(!d)return '';
  const reason={
    contained:'按创建时间与标明截止日，A 的时间范围在 B 内。仍需核查事件定义、例外、来源及最新澄清。',
    earlier_start:'A 更早开始。需补查 A 独有的早段是否触发，即使相差不足一秒也不自动忽略。',
    ends_later:'A 更晚截止。请检验只在 B 截止后发生的情形，不能仅凭日期推出 B。',
    exception:'正文提及例外结算，先核查相关条款和对支付的影响。',
    unbound:'未定位到明确的从市场创建起至指定日期的美东时间条款。请阅读完整规则。',
    check_rules:'规则、事件身份、时间口径或字段未通过一致性核查，请逐条比对原文。'
  };
  return `<section id="reviewDates" class="smallcopy"><b>截止日核查 · 仅线索</b>
    <p>标题所列日期 A ${esc(d.dates[0])} → B ${esc(d.dates[1])}</p>
    ${d.starts?`<p>创建时间 A ${esc(d.starts[0])}<br>创建时间 B ${esc(d.starts[1])}</p>`:''}
    ${d.gap_us>0?`<p>A 比 B 早开始 ${esc((d.gap_us/1000000).toFixed(6))} 秒</p>`:''}
    ${d.late_confirmation===true?'<p><b>另有确认期限</b> · 截止后可能再等待三个美东日历日。分别核对事件发生时间与证据确认时间。</p>':''}
    <p>${esc(reason[d.window]||'缺少时间核查依据。')} 此提示不提供定价许可。</p></section>`;
}

function wideSupply(d){
  if(!d)return '';
  if(d.state!=='recorded'){
    const reason=d.state==='missing'?'缺少留存记录':d.state==='unresolved'?'有更新的检查，尚未见配套结果':'记录不一致';
    return '<p id="wideSupply">跨领域搜索批次 · '+reason+'，是否达到启动门槛未知。</p>';
  }
  const title=d.outcome==='short'?'初选还差 '+number(d.shortfall)+' 个代表':
    d.outcome==='after_refresh'?'刷新后还差 '+number(d.shortfall)+' 个代表':'数量达到门槛';
  return `<details id="wideSupply"><summary>最近一次跨领域搜索检查 · ${title}</summary>
    <p>${stamp(d.at)} · 读取时距检查 ${number(d.age)} 秒。初选 ${number(d.available)} 个代表，最低 ${number(d.minimum)} 个。
    ${d.outcome==='short'?'初选数量不足，这次未进入规则刷新和新批次提名。':'刷新后选中 '+number(d.selected)+' 个代表。'}</p>
    <p class="smallcopy">这项后台任务从目录另选代表，同一事件和同一标题模板各取一份，再排除先前展示过的事件及模板。它不逐条消费上面的待审方向。只表示当次供给，不能由此推断今天的审核额度、调用或结果。</p></details>`;
}

async function openReviewWindow(){
  if(mode!=='live'||!state.deployment?.review_window)return;
  sheet('<small>广域采集器 · 已归档轮次</small><h2>审核去重</h2><div id="reviewWindow" aria-live="polite">正在核对方向、规则版本和取价记录…</div>');
  const host=$('#reviewWindow');
  const current=()=>host.isConnected&&mode==='live'&&$('#sheet').open;
  function retry(message){
    host.innerHTML='<p>'+esc(message)+'</p><button class="link">重新读取</button>';
    host.querySelector('button').onclick=openReviewWindow;
  }
  let data;
  try{data=await api('/api/research/reviews?mode=live');}
  catch(error){if(current())retry('读取失败 · '+actionMessage(error));return;}
  if(!current())return;
  if(data.state==='empty'){retry('暂无留存的审核轮次。');return;}
  if(data.state!=='recorded'){retry('审核数量未知，轮次证据缺失或矛盾。'+(data.reason||''));return;}
  const {all_logged:x,recorded:a,diverse:b}=data.results;
  const rows=data.versions.slice().sort((a,b)=>b.visits.length-a.visits.length);
  const stages={unrequested:'未取价',first_priced:'首次取价 · 有价',first_blocked:'首次取价 · 受阻',
    repeat_priced:'回访 · 有价',repeat_blocked:'回访 · 受阻'};
  const reach=data.reach,prior=reach?.state==='recorded';
  const pairStats=data.pair_history?.state==='recorded'?data.pair_history.stats:null;
  const pairLabels={proof_gap:'有证明 · 此前未见取价请求',proof_seen:'有证明 · 以前请求过',
    pending_gap:'缺审核名额 · 此前未见取价请求',other_gap:'其余未证 · 此前未见取价请求',other_seen:'未证 · 以前请求过'};
  const pairSupply=()=>{
    if(!pairStats)return '<p class="smallcopy">此前的市场对请求无法核清，不能判断可供首次取价的组合数量。</p>';
    const before=pairStats.proof_gap,seen=pairStats.proof_seen;
    return `<details id="pairSupply"><summary>有证明、此前未见取价请求的市场对 · ${number(before.pairs)} 对</summary>
      <p>原记录确认 ${number(before.visits+seen.visits)} 次方向证明。其中 ${number(seen.visits)} 次在本轮开始前已见这个市场对的取价请求。</p>
      <div class="pair-stats">${Object.entries(pairLabels).map(([key,label])=>{
        const v=pairStats[key];
        return `<button type="button" data-pair-stage="${key}" data-versions="${v.versions}">
          <span>${esc(label)}</span><b>${number(v.pairs)} 对</b>
          <small>${number(v.visits)} 次审核 · ${number(v.requested)} 次取价</small></button>`;
      }).join('')}</div>
      <p class="smallcopy">点击查看对应方向与规则。逐轮对照 ${esc(reach.begin)} 起、该轮开始前已发布的记录，含此前轮次，未覆盖日期 ${esc(reach.missing_days.join('、')||'无')}。未见不代表首次。两方向按同一对统计，换版需重新核验。同一对可跨行，不要相加。</p></details>`;
  };
  const priorText={unseen:'未见请求',attempted:'请求过、未见有价',priced:'已有价'};
  const furthest={no_slot:'全缺审核名额',other:'其他未证',unquoted:'有证明未取价',blocked:'已取价受阻',priced:'有价'};
  const events=t=>(t.events||[]).filter(id=>prior&&reach.by_id[id]);
  const fits=(t,f)=>events(t).some(id=>{
    const [before,after]=reach.by_id[id];
    return f==='absent'&&before==='unseen'||f==='awaiting'&&before==='unseen'&&after==='no_slot'
      ||f==='noPriorPrice'&&before==='attempted'||f==='already'&&before==='priced';
  });
  const eventNote=t=>events(t).map(id=>{
    const [before,after]=reach.by_id[id];
    return '事件 '+id+' · 先前'+priorText[before]+' · 本窗口最佳记录为'+furthest[after];
  }).join(' / ');
  const reachView=()=>{
    if(!reach)return '';
    if(!prior)return '<p>先前取价轨迹未知 · '+(reach.state==='empty'?'窗口开始前没有留存记录':'历史记录缺失或不一致')+'。仅展示本窗口审核。</p>';
    const summary=Object.entries(priorText).map(([key,label])=>{
      const bucket=reach.buckets[key];
      return [label,{...bucket,total:Object.values(bucket).reduce((n,v)=>n+v,0)}];
    });
    return `<details id="eventReach"><summary>未见在先取价的 ${number(summary[0][1].total)} 个事件，卡在哪一步？</summary>
      <p>拆开跨事件标签，共 ${number(reach.events)} 个事件 ID。对照 ${esc(reach.begin)} 起至 ${stamp(reach.cutoff)} 审核开始前归档的 ${number(reach.rounds)} 轮。</p>
      ${coverageTable(summary,[['事件数','total'],...Object.entries(furthest).map(([k,v])=>[v,k])],'此前取价')}
      <p>同一 ID 只算一次，取本窗口走得最远的一步。组合中任一方向有价，涉及的两个事件都记作参与过有价组合。未见请求只表示在先记录中没找到。不同 ID 也可能受同一事件驱动。</p>
      <p>全缺审核名额指涉及该 ID 的记录全部缺名额。其他未证包括仍需证据、人工核查或被否定。有条件证明不保证可成交。</p>
      <p class="smallcopy">先前未分类请求 ${number(reach.unclassified)} 次，无法拆分标签 ${number(reach.unparsed_prior)} 个。本窗口无法拆分的审核 ${number(reach.unknown_visits)} 次。仅限留存记录。${reach.missing_days.length?'缺少日期 '+esc(reach.missing_days.join('、')):''}</p>
      <button class="link" id="findAwaiting">查看未见请求且全缺名额的方向 ${right}</button></details>`;
  };
  const missingDate=v=>v.deadline_hint&&v.visits.some(t=>t.pending_group);
  host.dataset.through=String(data.through);
  host.innerHTML=`<small>${stamp(1000*data.from_at)} 至 ${stamp(1000*data.through)} · 台北 · ${data.rounds} 轮</small>
    <div class="follow-stats" id="reviewCounts">${statTiles([['审核次数',number(x.reviews)],['方向和版本去重',number(x.versions)],['重复审核',number(x.reviews-x.versions)]])}</div>
    <p>涉及 ${number(x.pairs)} 个无向市场对，${number(x.groups)} 个已知事件组。临时审核 ${number(x.temporary)} 次，去重后 ${number(x.temporary_versions)} 个方向版本。</p>
    <p class="smallcopy">反向或规则版本不同会分开计数。同一版本也需要复核最新状态。窗口内第一次出现不代表首次发现，事件组按原标签统计。</p>
    ${pairSupply()}
    ${wideSupply(data.supply)}
    ${reachView()}
    ${data.scan_calls?`<p class="smallcopy" id="scanCallScope">扫描内审核 · ${number(data.scan_calls.zero||0)} 轮上限为 0，${number(data.scan_calls.used||0)} 轮用完正额度，${number(data.scan_calls.remaining||0)} 轮有余量，${number(data.scan_calls.unconfigured||0)} 轮未配置，${number(data.scan_calls.unknown||0)} 轮记录不足。后台每日审核另行调度，不能从扫描内名额推断每日额度已用完。</p>`:''}
    ${data.pending?`<details id="reviewPending"><summary>整个窗口都缺模型审核名额 · ${number(data.pending.only_groups)} 组</summary>
      <p>共 ${number(data.pending.visits)} 次记录缺名额，涉及 ${number(data.pending.versions)} 个方向版本和 ${number(data.pending.groups)} 个已知组。其中 ${number(data.pending.only_groups)} 组的每次审核都缺名额，共 ${number(data.pending.only_versions)} 个方向版本。</p>
      <p class="smallcopy">只统计本窗口留存的审核。未审不代表不成立，也不能推断提高额度会得到证明。${number(rows.filter(missingDate).length)} 个方向版本的标题仅截止日不同，可从下方筛选。</p></details>`:''}
    <details id="reviewContrast"><summary>相同审核名额下，分散选样有用吗？</summary>
      <p>每轮最多 ${data.slots} 个方向。两组保留前一半名额，实验组优先选择本轮未选、较早轮次未选的已知事件组，再考虑未选版本。</p>
      ${coverageTable([['原顺序',a],['分散选样',b]],[['审核','reviews'],['事件组','groups'],['有条件证明的组','proved_groups'],['有报价记录','priced'],['未取价','unrequested']],'离线回放')}
      <p>分散选样多覆盖 ${data.results.proof_groups_gained} 个有条件证明的组，漏掉 ${data.results.proof_groups_lost} 个。只比较留存的已审方向和历史报价交集。未取价的结果未知，未重跑盘口、复核当前规则或更改线上排序。</p></details>
    <div class="review-tools"><input id="reviewQuery" type="search" maxlength="120" placeholder="合约标题、市场 ID 或事件组" aria-label="筛选审核记录">
      <select id="reviewFilter" aria-label="核查范围"><option value="all">全部方向</option><option value="repeat">重复审核</option>
      ${pairStats?Object.entries(pairLabels).map(([k,v])=>`<option value="${k}">${esc(v)}</option>`).join(''):''}
      ${prior?'<option value="absent">涉及未见取价的事件</option><option value="awaiting">未见取价且全缺名额</option><option value="noPriorPrice">曾取价但未见有价</option><option value="already">此前已有价</option>':''}
      ${data.pending?'<option value="pending">整组缺模型审核名额</option><option value="date">缺名额 · 同标题不同截止日</option>':''}<option value="gain">分散选样多覆盖的证明组</option><option value="lost">分散选样漏掉的证明组</option><option value="temporary">有临时审核</option><option value="requested">有取价记录</option><option value="delayed">请求耗时超限</option><option value="first">有首次取价</option><option value="noQuote">从未取价（窗口内）</option></select></div>
    <div id="reviewList"></div><section id="reviewTrace" hidden></section>`;
  const list=$('#reviewList'),trace=$('#reviewTrace');
  let page=0,request=0;
  function draw(){
    request++;trace.hidden=true;list.hidden=false;
    const q=$('#reviewQuery').value.trim().toLowerCase(),f=$('#reviewFilter').value;
    const selected=rows.filter(v=>(!q||[v.a,v.b,...v.visits.map(t=>t.group),v.title_a,v.title_b].join(' ').toLowerCase().includes(q))&&
      (f==='all'||v.visits.some(t=>t.pair_history===f||t.contribution===f||fits(t,f))||(f==='date'&&missingDate(v))||(f==='pending'&&v.visits.some(t=>t.pending_group))||(f==='repeat'&&v.visits.length>1)||(f==='temporary'&&v.visits.some(t=>t.temporary))||
      (f==='delayed'&&v.visits.some(t=>t.delay_block))||(f==='requested'&&v.visits.some(t=>t.stage!=='unrequested'))||(f==='first'&&v.visits.some(t=>t.stage.startsWith('first_')))||(f==='noQuote'&&v.visits.every(t=>t.stage==='unrequested'))));
    const part=selected.slice(page*8,page*8+8);
    list.innerHTML=`<div class="sectionhead"><small id="reviewTotal">${number(selected.length)} 个方向版本 · 第 ${page+1} 页</small>
      <div><button class="link" id="reviewPrev" ${page?'':'disabled'}>上一页</button>
      <button class="link" id="reviewNext" ${(page+1)*8<selected.length?'':'disabled'}>下一页</button></div></div>
      ${part.map((v,i)=>`<button class="review-row" data-i="${i}"><span>${esc(v.title_a||v.a)}<br>→ ${esc(v.title_b||v.b)}
        <small>${esc(v.a)} → ${esc(v.b)} · ${esc(v.visits.at(-1).group||'事件组未知')} · ${esc(statusLabels[v.visits.at(-1).decision]||v.visits.at(-1).decision)}</small></span>
        <b>${v.visits.length} 次</b></button>`).join('')||'<p>没有符合筛选条件的记录。</p>'}`;
    $('#reviewNext').onclick=()=>{page++;draw();};
    $('#reviewPrev').onclick=()=>{page--;draw();};
    list.querySelectorAll('.review-row').forEach(btn=>btn.onclick=()=>show(part[Number(btn.dataset.i)]));
  }
  function show(v){
    list.hidden=true;trace.hidden=false;
    trace.innerHTML=`<button class="link" id="reviewBack">返回结果</button><p>${esc(v.title_a||v.a)}<br>→ ${esc(v.title_b||v.b)}</p>
      <small>方向版本 ${esc(v.key.slice(0,12))} · 按归档顺序选择一次审核</small>
      <div id="reviewVisits">${v.visits.map((t,i)=>`<button data-visit="${i}">${stamp(t.at)} · ${t.temporary?'临时审核':'队列审核'} · ${esc(stages[t.stage])}${t.contribution==='gain'?' · 分散多覆盖':t.contribution==='lost'?' · 分散漏掉':''}</button>`).join('')}</div>
      <p class="smallcopy" id="eventTrajectory"></p><div id="reviewProof"></div>`;
    $('#reviewBack').onclick=draw;
    const steps=[...trace.querySelectorAll('[data-visit]')];
    steps.forEach((btn,i)=>btn.onclick=async()=>{
      const t=v.visits[i],ticket=++request,body=$('#reviewProof');
      steps.forEach(item=>item.setAttribute('aria-pressed',String(btn===item)));
      const first=t.stage.startsWith('first_')?(t.first_group===true?'采集器标记为首次取价组':t.first_group===false?'新市场对，已有取价组':'首次取价组标记未知'):'';
      $('#eventTrajectory').textContent=[first,t.pair_history?'当轮市场对 · '+pairLabels[t.pair_history]:'',eventNote(t)].filter(Boolean).join('。');
      body.textContent='正在核对原规则…';
      try{
        const p=new URLSearchParams({mode:'live',run:t.run,id:t.id,review_key:v.key});
        const r=await api('/api/detail?'+p);
        if(!current()||request!==ticket)return;
        const c=r.candidate;
        if(r.run_id!==t.run||c.id!==t.id||c.queue_key!==v.key||c.a!==v.a||c.b!==v.b||
           c.review.status!==t.decision||c.review.reason!==t.reason)throw Error('saved_review_changed');
        body.innerHTML=`<p><b>${esc(statusLabels[t.decision]||t.decision)}</b> · ${esc(reasonText(t.reason)[0])}</p>
          ${['stale_book','asynchronous_books','request_latency_exceeded'].includes(c.quote_error)?quoteTimingExplanation(r.timing):''}
          ${reviewDeadline(r.deadline_hint)}
          ${t.stage==='unrequested'?'':reviewCapacity(r.rest_capacity)}
          <details><summary>核查依据与记录编号</summary><p>${esc(t.reason)}<br>${esc(t.group||'事件组未知')} · ${esc(t.run)}</p>
            <p>${esc(c.review.counterexample_attempt||'未留存反例检查')}</p></details>
          ${c.quote_error?'<p>'+esc(reasonText(c.quote_error)[0])+'</p>':''}
          ${[r.a,r.b].map((leg,j)=>`<details><summary>${j?'B':'A'} · ${esc(leg.question)}</summary>
          <pre class="rule">${esc(leg.description||'结算正文缺失')}</pre><small>来源 · ${esc(leg.resolutionSource||'未单列')}</small></details>`).join('')}
          <p class="smallcopy">采集器的历史核查，未确认最新澄清或交易条件。</p>
          ${state.actions?.workbench?'<button id="transferReview" class="link">带入双腿研究台 '+right+'</button>':''}`;
        if($('#transferReview'))$('#transferReview').onclick=()=>openWorkbench(v.a,v.b);
      }catch(error){if(current()&&ticket===request)body.textContent='本次证据不可用，记录可能已滚动移出或规则版本不符。'+actionMessage(error);}
    });
    const selectedFilter=$('#reviewFilter').value;
    const chosen=v.visits.findIndex(t=>{
      if(['date','pending'].includes(selectedFilter))return t.pending_group;
      if(selectedFilter==='delayed')return t.delay_block;
      if(selectedFilter==='requested')return t.stage!=='unrequested';
      if(selectedFilter==='first')return t.stage.startsWith('first_');
      if(selectedFilter==='temporary')return t.temporary;
      return t.pair_history===selectedFilter||t.contribution===selectedFilter||fits(t,selectedFilter);
    });
    (steps[chosen]||steps.at(-1)).click();
  }
  host.querySelectorAll('[data-pair-stage]').forEach(node=>node.onclick=()=>{
    $('#reviewQuery').value='';
    $('#reviewFilter').value=node.dataset.pairStage;
    page=0;draw();
    $('#reviewFilter').scrollIntoView({block:'center'});
  });
  if($('#findAwaiting'))$('#findAwaiting').onclick=()=>{
    $('#reviewQuery').value='';$('#reviewFilter').value='awaiting';page=0;draw();
    $('#reviewFilter').scrollIntoView({block:'center'});
  };
  $('#reviewQuery').oninput=$('#reviewFilter').onchange=()=>{page=0;draw();};
  draw();
}

async function openCoverageLedger(){
  sheet('<h2>目录与研究覆盖</h2><div id="researchLedger">正在读取…</div>');
  const body=$('#researchLedger');
  try{
    const d=await api('/api/research/overview?mode=live');
    const r=d.run, gamma=d.gamma, latest=d.gamma_latest, day=d.daily, ex=d.experiment, front=d.verified_frontier;
    const timing=d.decision_delay_replay, bridges=d.clause_bridge_comparison, workspace=d.workspace;
    const hasTiming=timing?.kind==='archived_real_quote_timing'&&Array.isArray(timing.rows);
    const marketRows=Object.entries(d.market_reasons).map(([key,counts])=>[key,{count:Object.values(counts).reduce((a,b)=>a+b,0),eligible:counts.eligible||0}]);
    const dayRows=Object.entries(day?.by_topic||{}).map(([key,counts])=>[key,{...counts,first:counts.first||0,priced:counts.priced||0}]);
    body.innerHTML=`${workspace?`<p id="orbitWorkspaceReceipt">本机整合档案 · ${displayCount(workspace.catalog_rows)} 个市场 ·
      ${displayCount(workspace.candidate_records)} 条候选版本 · ${displayCount(workspace.history_records)} 条原始研究记录。
      整合时间 ${stamp(workspace.assembled_at)}。实时采集进度以本页下方的正常轮次为准。</p>`:''}
      <div class="compact-stats">${statTiles([['全市场开放',gamma?.exhausted&&!gamma.evicted_this_cycle?displayCount(gamma.retained_this_cycle)+'（游标遍历）':'未知'],
      ['历史见过 ID',displayCount(d.historical_seen)],['滚动保留',displayCount(d.rolling_retained)],['独立索引',displayCount(d.catalog_rows)],
      ['本轮目录',displayCount(r?.catalog_count)],['本轮合格',displayCount(r?.eligible_count)]])}</div>
      <p>读取 ${stamp(d.at)} · 目录同步 ${stamp(d.sync?.as_of)} · 正常轮次 ${stamp(r?.finished_at)}。历史见过 ID 无开放状态保证。独立索引保留旧记录和来源。</p>
      <p>官方 Gamma 开放目录读取 ${displayCount(gamma?.cycle_pages)} 页，当前遍历保留 ${displayCount(gamma?.retained_this_cycle)} 个去重 ID。${gamma?.exhausted?'游标已结束。':'游标尚未结束。'}</p>
      ${latest?.length?`<h3>最大编号样本</h3>
        ${latest.map(batch=>`<p>${batch.tag_id==null?'全市场':'Polymarket 标签 #'+esc(batch.tag_id)} ·
          ${displayCount(batch.cycle_pages)} 页 · 读取 ${displayCount(batch.rows_this_cycle)} 份 · 保留 ${displayCount(batch.retained_this_cycle)} 份 ·
          读取时本地未收录 ${displayCount(batch.new_to_index_this_cycle)} 份 · ${stamp(batch.as_of)}</p>`).join('')}
        <button id="latestCatalogView" class="link">查看本次最大编号样本</button>`:''}
      <h3>目录领域 · 入库筛查</h3>${coverageTable(marketRows,[['目录合约','count'],['合格','eligible']])}
      <details><summary>按领域展开目录排除原因</summary>
      ${Object.entries(d.market_reasons).map(([key,reasons])=>`<h4>${esc(labelTopic(key))}</h4><dl class="fact-list">${excludedList(Object.fromEntries(Object.entries(reasons).filter(([status])=>status!=='eligible')))||'无已记录限制'}</dl>`).join('')}</details>
      <h3>最近保存轮次</h3><p>检索方向 ${displayCount(r?.coverage?.semantic_pairs_retrieved)} · 审核上限 ${displayCount(d.limits?.candidate_limit)} · 实际审核 ${displayCount(r?.coverage?.semantic_pairs_reviewed)} ·
        条件证明 ${displayCount(r?.review_counts?.proven)} · 取价 ${displayCount(r?.quote_attempts)} · 有效 ${displayCount(r?.valid_quotes)} · 达标 ${displayCount(r?.positive_snapshot_quotes)}。</p>
      <div id="queueAdmission"><p>存档队列 ${d.queue==null?'未知':number(Object.values(d.queue).reduce((x,y)=>x+y,0))} / ${number(d.limits?.discovery_queue_limit)} 条。
        本轮未获队列名额 ${number(r?.coverage?.queue_admission_deferred)} 条，另有 ${number(r?.coverage?.transient_reviews)} 条临时审核。</p>
        <p>未获名额的候选没有在这一轮进入审核。临时审核计入实际审核，但未写入持久队列。以上数量均不代表独立事件或有效证明。</p>
        <button id="openBacklog" class="link">查看已证明但没有取价记录的候选</button></div>
      <p>目录容量 ${displayCount(d.limits?.discovery_pool_limit)} · 目录新鲜限制 ${displayCount(d.limits?.catalog_ttl_seconds)} 秒 ·
        回访额度 ${displayCount(d.limits?.revisit_limit)} · 盘口年龄限制 ${displayCount(d.limits?.max_book_age_seconds)} 秒。</p>
      <details><summary>本轮合约与报价排除</summary><dl class="fact-list">${excludedList(r?.excluded)}${excludedList(r?.quote_reasons)}</dl></details>
      ${hasTiming?`<details id="quoteTimingStudy"><summary>真实盘口历史回放 · 报价时机</summary>
        <p>来源 ${esc(timing.archives.map(a=>a.name).join('、'))} 的留存盘口 · 最新观察 ${stamp(timing.archive_end)}。两种策略每时段最多检查一次。
        延迟为回放设定。最新盘口指决策前已收到的盘口。不同新增报价按组合、份额、成本与净下界去重。</p>
        <label for="quoteTimingScope">观察口径</label> <select id="quoteTimingScope">
          <option value="cross_market">跨市场对照</option><option value="same_market">同合约基准</option>
        </select><div id="quoteTimingRows"></div>
        <p>未验证实时成交或收益。最新盘口重算是在同一历史样本上追加的探索对照。</p></details>`:''}
      <h3>已归档候选状态</h3><dl class="fact-list">${Object.entries(d.queue||{}).map(([status,count])=>`<div><dt>${esc(explorerStatus[status]||status)}</dt><dd>${displayCount(count)}</dd></div>`).join('')}</dl>
      <h3>模型辅助发现</h3><p>当天保留的模型调用 ${displayCount(d.ai?.codex_calls)} 次、提名 ${displayCount(d.ai?.codex_nominated)} 条、审查回执 ${displayCount(d.ai?.codex_reviews)} 条。提名需经过独立证明，离线对照未调用模型。</p>
      <h3>首次取价与有效报价领域</h3><p>${esc(day?.date||'未知日期')} · 已保存逐对明细 · ${displayCount(day?.attempts)} 次请求，其中回访 ${displayCount(day?.repeats)}。</p>
      ${coverageTable(dayRows,[['日内去重组合','unique'],['首次取价组合','first'],['日内有价组合（含回访）','priced']])}
      ${bridges?`<details id="clauseBridgeStudy"><summary>跨事件结算条款检索</summary>
        <p>冻结 ${stamp(bridges.snapshot_at)} · 目录 ${displayCount(bridges.catalog_count)} 个 · 合格 ${displayCount(bridges.eligible_count)} 个。
        各组最多 ${displayCount(bridges.budget_per_arm)} 个审核名额，未请求盘口。</p>
        ${coverageTable(Object.entries(bridges.arms).map(([arm,row])=>[arm==='outcome_clause'?'结算条款':'传统标题 / 规则',row]),
          [['保存候选','candidate_pairs'],['标题无共同实词','title_disjoint']],'检索方法')}
        <button id="clauseBridgeView" class="link">打开已保存的跨事件候选</button></details>`:''}
      ${front?`<h3>独立事件候选</h3><p>目录检查 ${stamp(front.at)} · 扫过 ${displayCount(front.searched_markets)} 个近期合格合约 ·
        本轮新存 ${displayCount(front.persisted_event_families)} 个未取价事件家族 · 累计保留 ${displayCount(front.retained_event_families)} 个。
        ${front.include_retained?`本轮 ${displayCount(front.by_status?.needs_evidence??0)} 个需刷新规则，${displayCount(front.by_status?.unreviewed??0)} 个待做逻辑审核。`:'此步骤只核查规则。'}</p>
        ${front.balanced_portfolio?`<p>本轮按已核对标签分配审核名额。另有 ${displayCount(front.excluded?.existing_portfolio_subject??0)} 个候选使用已经研究的同一收益率曲线。</p>`:''}
        ${coverageTable(Object.entries(front.by_topic).map(([key,count])=>[key,{count}]),[['新增事件组','count']])}
        <div class="actions"><button id="equityView" class="link">美股与 ETF · 收盘门槛</button><button id="frontierPoolView" class="link">本批提名 · 核查两腿状态</button>
        <button id="verifiedFrontierView" class="link">查看已保存的离线提名</button></div>`:''}
      ${ex?`<h3>同预算离线筛查</h3><p>冻结 ${stamp(ex.at)} · ${ex.fresh_markets} 份新鲜合格输入 · 每组审核 ${ex.equal_review_budget}。各组均未请求盘口，新组合可定价性未知。</p>
      ${coverageTable(Object.entries(ex.arms).map(([key,row])=>[researchNames[key]||key,{...row,proven:row.by_verdict.proven||0}]),[['候选事件组','event_groups'],['条件证明','proven'],['可安排取价','planned_requests'],['计划首次','planned_first']])}`:''}`;
    if(hasTiming)archivedTimingStudy(body,timing);
    body.querySelector('#openBacklog').onclick=()=>openResearchExplorer('candidates','',null,'collector','quote_pending');
    const sample=body.querySelector('#latestCatalogView');
    if(sample)sample.onclick=()=>openResearchExplorer('markets','',null,'latest');
    const bridgeList=body.querySelector('#clauseBridgeView');
    if(bridgeList)bridgeList.onclick=()=>openResearchExplorer('candidates','',null,'offline');
    const stocks=body.querySelector('#equityView');
    if(stocks)stocks.onclick=()=>openResearchExplorer('candidates','',null,'equity');
    const recent=body.querySelector('#frontierPoolView');
    if(recent)recent.onclick=()=>openResearchExplorer('candidates','',null,'frontier');
    const saved=body.querySelector('#verifiedFrontierView');
    if(saved)saved.onclick=()=>openResearchExplorer('candidates','',null,'offline');
  }catch(error){
    body.textContent=error.message==='market_index_not_ready'?'目录尚未同步。':'无法读取覆盖 · '+actionMessage(error);
  }
}
async function openCoverage(){
  sheet('<h2>研究漏斗</h2><div id="coverageBody">正在读取目录与研究记录…</div>');
  const body=$('#coverageBody');
  try{
    const data=await api('/api/discovery/coverage?mode=live');
    const d=data.catalog, scan=data.scan, q=data.request_quality, c=data.comparison;
    const requested=q?q.first.requests+q.revisit.requests:null;
    const share=requested?(100*q.revisit.requests/requested).toFixed(1)+'%':'未知';
    const cross=Object.entries(scan?.by_topic||{}).filter(([key])=>key!=='baseline').map(([,row])=>row);
    const stages=[['目录合约',scan?.catalog],['符合条件',scan?.eligible],['候选事件组代理',scan?.candidate_groups],
      ...[['跨市场候选方向','candidates'],['已证明方向','proven'],['可定价','priced'],['达标','qualified']]
        .map(([label,field])=>[label,scan?cross.reduce((n,row)=>n+row[field],0):null])];
    const keys=Array.from(new Set([...Object.keys(d?.by_topic||{}),...Object.keys(scan?.by_topic||{})]));
    body.innerHTML=`<div class="compact-stats funnel-stages">${statTiles(stages.map(([key,v])=>[key,displayCount(v)]))}</div>
      <p>轮次 ${esc(scan?.run||'未知')} · ${stamp(scan?.at)}。合约、事件组与候选方向的计数单位不同。事件组是公开 ID 代理，经济独立性未知。</p>
      <details><summary>查看该轮合约排除原因</summary><dl class="fact-list">${excludedList(scan?.excluded)||'<div><dt>记录未知</dt></div>'}</dl></details>
      <h3>按领域核对</h3><label for="funnelSector">领域筛选</label> <select id="funnelSector"><option value="">全部领域</option>
       ${keys.map(key=>`<option value="${esc(key)}">${esc(funnelNames[key]||key)}</option>`).join('')}</select>
      <div id="funnelTables"></div>
      <h3>今日请求分配</h3>
      <p>${esc(data.survey_day||'台北日期未知')} · ${displayCount(q?.revisit.requests)} 次回访 / ${displayCount(requested)} 次尝试（${share}）。新增事件组 ${displayCount(data.new_groups)} 个。分母为同一读取时点有逐对记录的完成轮次。</p>
      ${q?quoteQualityTable(q):'<p>暂无可核查的取价记录。</p>'}
      <h4>同轮、等请求量对照</h4>
      ${c?.matched_requests_per_arm?`<p>在同时含首次和回访的 ${c.matched_rounds} 轮，按保留顺序每组取 ${c.matched_requests_per_arm} 次。
      首次 ${c.arms.first.priced} 次可定价、覆盖 ${c.arms.first.groups} 个事件组代理；回访 ${c.arms.revisit.priced} 次可定价、覆盖 ${c.arms.revisit.groups} 个。
      达标 ${c.arms.first.qualified} / ${c.arms.revisit.qualified}。</p>`:'<p>无同轮匹配请求，结果未知。</p>'}
      <p class="smallcopy muted">这是已发生请求的对照。未选组合的盘口不可见，改配额度的效果未知。</p>`;
    function filterRows(rows,key,sort){
      return Object.entries(rows||{}).filter(([k])=>!key||k===key).sort((a,b)=>b[1][sort]-a[1][sort]);
    }
    function renderSector(key){
      const catalog=filterRows(d?.by_topic,key,'markets');
      body.querySelector('#funnelTables').innerHTML=`<h4>当前保留目录 · ${stamp(data.as_of)}</h4>
        <p class="smallcopy muted">用该轮条件复核近期抓到的目录。目录和已完成轮次分开统计。领域由体育类型与标题线索推断，未知保留，事件 ID 可跨领域重复。</p>
        ${coverageTable(catalog,[['合约','markets'],['合格','eligible'],['事件 ID','events'],['合格事件 ID','eligible_events']])}
        ${key&&catalog[0]&&Object.keys(catalog[0][1].excluded).length?`<details><summary>该领域排除原因</summary><dl class="fact-list">${excludedList(catalog[0][1].excluded)}</dl></details>`:''}
        <h4>选中轮次的候选</h4><p class="smallcopy muted">依据冻结的证明类别、规则及标题，领域与目录代理可能不同。</p>
        ${coverageTable(filterRows(scan?.by_topic,key,'candidates'),[['方向','candidates'],['已证明','proven'],['已取价','requested'],['可定价','priced'],['达标','qualified']])}
        ${key&&catalog.length&&scan?.run?'<div id="eventExplorer"></div>':''}`;
      const explorer=body.querySelector('#eventExplorer');
      if(explorer)eventExplorer(explorer,key,scan.run);
    }
    const select=body.querySelector('#funnelSector');
    select.onchange=()=>renderSector(select.value);
    renderSector('');
  }catch(error){
    body.textContent='研究漏斗暂不可用 · '+actionMessage(error)+'。关闭后可重试。';
  }
}


async function activity(){
  const w=state.scout||{}, s=w.stream||state.run?.stream_observation;
  const saved=state.progress;
  const mark=state.source?.progress_at;
  const info=state.deployment?.observer?'从原采集器持有的 SQLite 研究库读取，未启动额外采集器。':'本机服务的扫描状态。';
  sheet(`<h2>运行详情</h2><p>${info}</p><small>接口 ${displayCount(state.deployment?.api_version)} · 代码 ${esc(state.deployment?.code_id?.slice(0,12)||'未知')}</small>
    <dl class="fact-list"><div><dt>已记录的扫描阶段</dt><dd>${esc(saved?.stage || (saved?.running===false?'初始扫描结束':'未知'))} · ${stamp(mark)}${state.source?.progress_recent===false?' · 旧标记':''}</dd></div>
    <div><dt>最近录得异常</dt><dd>${state.last_failure?.at?esc(stamp(state.last_failure.at))+' · ':''}${esc(state.last_failure?.error || '无可用异常记录')}</dd></div></dl>
  <div id="day">正在读取过去 24 小时的记录…</div>
  <dl class="fact-list"><div><dt>初始快照</dt><dd>${esc(stamp(state.run?.finished_at))}</dd></div>
  <div><dt>本次启动后完成</dt><dd>${number(w.rounds)} 轮</dd></div>
  <div><dt>本次启动后首次取价的事件组</dt><dd>${number(w.totals?.first_groups)}</dd></div>
  <div><dt>本次启动后首次取价</dt><dd>${number(w.totals?.first)} 对</dd></div>
  <div><dt>本次启动后重复跟踪</dt><dd>${number(w.totals?.repeat)} 对次</dd></div>
  <div><dt>累计见过的合约</dt><dd>${number(state.run?.discovery?.catalog?.unique_market_ids_seen)}</dd></div>
  <div><dt>最近一轮跟踪时长（连接有效）</dt><dd>${s?.covered_seconds==null?'—':s.covered_seconds+' 秒'}</dd></div>
  <div><dt>上次跟踪中能计算成本</dt><dd>${number(s?.valid_pairs)} 对</dd></div></dl>
  <p>同一事件里的不同门槛会形成多对组合。事件组按公开事件 ID 统计，组与组之间也可能有关联。</p>
  <p>同一对合约互换方向或更新规则都不会重复计入首次取价。订阅期间，两边报价必须来自同一次连接。通过时效、成本和风险检查后才会模拟下单。Codex 审核独立计数，模型结论不会触发交易。</p>`);
  const target=$('#day');
  try{
    const d=await api('/api/discovery/day?mode=live');
    const recent=(d.recent||[]).slice(-10).sort((a,b)=>Date.parse(a.at)-Date.parse(b.at));
    const peak=Math.max(1,...recent.map(row=>row.valid??0));
    const trend=recent.length?`<h4>最近轮次的可定价次数</h4><p class="smallcopy muted">采用采集轮次当时记录，可能含后续补价或已撤回的证明。总览按当前可复核的快照统计。</p><div class="sectors">${recent.map(row=>`<div><span>${esc(stamp(row.at))}</span>${row.valid==null?'':`<progress aria-label="可定价次数" value="${esc(row.valid)}" max="${peak}"></progress>`}<b>${displayCount(row.valid)}</b></div>`).join('')}</div>`:'';
    target.innerHTML=`<h3>过去 24 小时 · ${number(d.rounds)} 轮已完成</h3>
      <p>新覆盖 ${number(d.first_groups)} 个事件组，首次取价 ${number(d.first)} 对，重复 ${number(d.repeat)} 次。快照中有 ${number(d.valid)} 次能计算成本，${number(d.positive)} 次为正。</p>
      <p>有效盘口跟踪 ${number(Math.round(d.covered_seconds))} 秒。跟踪中有 ${number(d.stream_positive)} 对次出现正价差。</p>
      ${trend}
      ${d.rounds?`<details><summary>最近几轮的首次与重复取价</summary>
      <div class="tablewrap"><table><thead><tr><th>扫描时间</th><th>首次</th><th>重复</th><th>可定价</th></tr></thead><tbody>
      ${d.recent.map(r=>`<tr><td>${esc(stamp(r.at))}</td><td>${number(r.first)}</td><td>${number(r.repeat)}</td><td>${number(r.valid)}</td></tr>`).join('')}
      </tbody></table></div></details>`:''}`;
  }catch(e){target.textContent='跨轮统计暂不可用。'}

}
async function watch(enabled){
  $('#watch').disabled=true;
  try{
    await api('/api/watch',{method:'POST',headers:{'Content-Type':'application/json','X-Lab-Action':'1'},body:JSON.stringify({enabled,source:'dashboard'})});
    toast(enabled?'已启动本机持续扫描':'已请求暂停，本轮处理完后停止');
    await refresh();
  }catch(e){toast(actionMessage(e));if($('#watch')) $('#watch').disabled=false}
}

function actionMessage(error) {
  if(error.name==="TypeError")return "网络连接中断";
  if(error.message==='read_timeout')return '连接超时';
  if(error.message==='invalid_research_response')return '研究接口响应无法读取';
  const labels={missing_admission_snapshot:'没有已核对的满队快照。',admission_record_changed:'回放记录与两腿证据不一致。',admission_verdict_changed:'当前复算结果已经变化，请重新核对。',
    equity_pair_changed:'目录或候选发生变化，请返回列表重新核对。',
    equity_invalid_catalog:'目录原件无法解码，未生成候选。',
    equity_slice_limit:'标题命中超过本次读取上限，未截断统计。',
    nomination_batch_changed:'提名批次已经变化，请返回列表重新核对。',
    nomination_batch_inconsistent:'提名与该批次的清单不一致，已停止展示。',
    nomination_batch_unavailable:'没有保存提名批次，数量未知。',
    nomination_batch_incomplete:'提名批次的原件不完整，数量未知。',
    component_scan_limit:'目录超出本机核查容量，未返回不完整的结果。',saved_market_changed:'规则记录已换版，请返回列表重新查询。',market_not_retained:'记录已移出，请返回列表重新查询。',
    collector_owned_elsewhere:'由原采集器管理。此面板只能读取已保存数据。',
    dashboard_is_read_only:'此服务为只读，扫描控制不可用。',
    pause_watch_before_manual_scan:'先暂停持续扫描，才能启动单次扫描。',
    scan_already_running:'扫描已经在运行。',
    paper_emergency_stop:'当前处于紧急停止状态。',
    research_database_unavailable:'研究数据库暂时无法读取。',
    not_found:'服务路由缺失。请打开最新的 Orbit 本地面板。'};
  return labels[error.message] || (error.status ? 'HTTP '+error.status+' · ' : '') + error.message;
}
function render() {
  if (!state) return;
  const opened = new Set(
    [...document.querySelectorAll("#workspace details[open]")].map(
      (x) => x.querySelector("summary")?.textContent,
    ),
  );
  const focused = document.activeElement?.matches("input")
    ? {
        id: document.activeElement.id,
        value: document.activeElement.value,
        start: document.activeElement.selectionStart,
        end: document.activeElement.selectionEnd,
      }
    : null;
  const r = state.run, f=state.forward;
  $("#demoMode").classList.toggle("active", mode === "demo");
  $("#liveMode").classList.toggle("active", mode === "live");
  const demo=mode==='demo', landing=tab==='discovery', study=['overview','relations'].includes(tab);
  $('#notice').hidden=!demo && !state.dailyError && !readError;
  $('#notice').textContent=demo?'演示模式 · 全部行情与成交均为合成示例':
    readError?'读取研究库失败 · '+actionMessage(readError)+' · 保留上次结果':
    state.dailyError?'日报读取失败 · '+actionMessage(Error(state.dailyError))+(state.daily?' · 保留上次可用汇总':' · 暂无可用汇总'):'';
  $('#metrics').hidden=!landing;
  $('#tools').hidden=landing||tab==='portfolio';
  document.querySelectorAll('[data-tab]').forEach(b=>{
    const current=b.closest('nav')&& !landing && tab!=='portfolio'?'research':tab;
    b.classList.toggle('active',b.dataset.tab===current);
  });
  if(!landing){
    $('#decision').innerHTML='<h2 class="page-title">'+(tab==='portfolio'?'模拟持仓':'研究')+'</h2>';
    if(study)renderDecision(f);
  }
  if(landing)home();
  else if(tab==='queue')renderDiscovery();
  else if (tab === "overview") renderOverview();
  else if (tab === "relations") renderRelations();
  else if (tab === "portfolio") renderPortfolio();
  else {
    if (!r) {
      $("#workspace").innerHTML = emptyPanel(
        "还没有单次扫描档案",
        "在发现页开始扫描，或切换至演示。",
      );
      return;
    }
    if (archiveTab === "timeline") renderTimeline();
    else renderCandidates();
    $("#workspace").insertAdjacentHTML(
      "afterbegin",
      `<div class="archive-nav" aria-label="扫描档案分类">${[
        ["opportunities", "候选与审核"],
        ["rejected", "拒绝与待核实"],
        ["timeline", "扫描过程"],
      ]
        .map(
          ([key, label]) =>
            `<button data-archive="${key}" class="${archiveTab === key ? "active" : ""}">${label}</button>`,
        )
        .join(
          "",
        )}</div><p class="muted smallcopy">以下是最近一次单次扫描档案，与固定关系组的持续研究分别记账。</p>`,
    );
    document.querySelectorAll("[data-archive]").forEach(
      (b) =>
        (b.onclick = () => {
          archiveTab = b.dataset.archive;
          selected = null;
          detail = null;
          render();
        }),
    );
  }
  document.querySelectorAll("#workspace details").forEach((x) => {
    if (opened.has(x.querySelector("summary")?.textContent)) x.open = true;
  });
  if (focused?.id) {
    const el = document.getElementById(focused.id);
    if (el) {
      el.value = focused.value;
      el.focus({ preventScroll: true });
      if (el.type !== "number" && focused.start != null)
        el.setSelectionRange(focused.start, focused.end);
    }
  }
}
function renderCandidates() {
  const rs = rows(),
    reject = archiveTab === "rejected";
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>${reject ? "拒绝与待核实" : "最近一轮"}</h2><div class="filters"><input id="search" aria-label="筛选候选" placeholder="搜索合约或状态" value="${esc(filter)}"><small>${rs.length} RECORDS</small></div></div><div class="panel tablewrap"><table><thead><tr><th>RELATION / NO(A) + YES(B)</th><th>状态</th><th>每腿份数</th><th>资金＋缓冲</th><th>条件净收益</th></tr></thead><tbody>${
      rs
        .slice(0, 150)
        .map(
          (c) =>
            `<tr class="clickable ${selected === c.id ? "selected" : ""}" data-id="${esc(c.id)}" tabindex="0"><td class="question">${esc(c.question_a)}<span class="subquestion">${c.a === c.b ? "YES + NO · 同一二元条件" : "⇒ " + esc(c.question_b)}</span></td><td>${pill(c.status)}</td><td class="mono">${esc(c.curve?.best?.quantity ?? "—")}</td><td class="mono">${money(c.curve?.best?.capital)}</td><td class="mono ${c.status==="positive_conditional_quote" ? "positive" : "negative"}">${money(c.curve?.best?.net_floor)}</td></tr>`,
        )
        .join("") ||
      '<tr><td colspan="5" class="empty">没有符合条件的候选</td></tr>'
    }</tbody></table></div><div id="detail"></div><div class="researchnote"><b>覆盖与淘汰原因</b><br>${esc(state.run.scope)}<br>目录排除 ${esc(JSON.stringify(state.run.excluded))}<br>报价 / 审核原因 ${esc(JSON.stringify(state.run.quote_reasons))}${state.run.catalog_errors.length ? "<br>目录错误 " + esc(JSON.stringify(state.run.catalog_errors)) : ""}<details><summary>连接错误及最近成功取样</summary><pre class="rule">${esc(JSON.stringify({ last_success: state.run.last_book_success, errors: state.run.book_errors, AI: state.run.ai }, null, 2))}</pre></details></div>`;
  $("#search").oninput = (e) => {
    filter = e.target.value;
    const pos = e.target.selectionStart;
    renderCandidates();
    $("#search").focus();
    $("#search").setSelectionRange(pos, pos);
  };
  document.querySelectorAll("[data-id]").forEach((el) => {
    el.onclick = () => choose(el.dataset.id);
    el.onkeydown = (e) => {
      if (e.key === "Enter") choose(el.dataset.id);
    };
  });
  if (detail && selected) renderDetail();
}
function detailError(error) {
  return ({
    saved_price_evicted:'原轮次已移出缓存，不能保存或复算。请重新读取补价回放。',
    saved_price_changed:'原报价已变化，本次没有改用其他价格。请重新打开记录。',
    invalid_saved_price:'未找到匹配的原始双腿证据。',
    saved_price_trace_incomplete:'原始观察不完整，无法复算。',
    invalid_receipt_quantity:'请输入正数，最多八位小数。',
    receipt_too_large:'证据超过单笔大小限制，本次未导出。',
    snapshot_no_longer_retained:'该轮证据已超过留存范围。可刷新查看最新记录。',
    candidate_not_found:'该候选不在选中的扫描记录中。',
    saved_market_evidence_unavailable:'该轮没有保留完整的合约证据。',
  })[error.message] || `无法打开证据（${error.message}）。`;
}
async function choose(id) {
  const run=state?.run?.id, archive=archiveTab, context=mode;
  if(!run)return;
  try {
    const data = await api(`/api/detail?mode=${context}&run=${encodeURIComponent(run)}&id=${encodeURIComponent(id)}`);
    if(tab!=='research'||archive!==archiveTab||context!==mode||state?.run?.id!==run)return;
    detail=data;
    selected = id;
    render();
  } catch (e) {
    if(tab==='research'&&archive===archiveTab&&context===mode)toast(detailError(e));
  }
}
function chart(rows) {
  if (!rows?.length) return "";
  const pts = rows.map((r) => [n(r.quantity), n(r.net_floor)]),
    xmin = 0,
    xmax = Math.max(...pts.map((p) => p[0]), 1),
    ymin = Math.min(0, ...pts.map((p) => p[1])),
    ymax = Math.max(0.1, ...pts.map((p) => p[1]));
  const x = (v) => 40 + (v / xmax) * 410,
    y = (v) => 125 - ((v - ymin) / (ymax - ymin)) * 105;
  return `<svg class="chart" viewBox="0 0 470 160" role="img" aria-label="不同份数下的条件净收益，横轴份数，纵轴美元"><line x1="40" y1="${y(0)}" x2="450" y2="${y(0)}" stroke="#b0bbc9" stroke-dasharray="4 3"/><line x1="40" y1="15" x2="40" y2="125" stroke="#b7c4d5"/><polyline fill="none" stroke="#007aff" stroke-width="2.5" points="${pts.map((p) => x(p[0]) + "," + y(p[1])).join(" ")}"/>${pts.map((p) => `<circle cx="${x(p[0])}" cy="${y(p[1])}" r="3" fill="#007aff"><title>${p[0]} shares / $${p[1].toFixed(4)}</title></circle>`).join("")}<text x="0" y="20" font-size="9" fill="#7895af">$${ymax.toFixed(2)}</text><text x="0" y="127" font-size="9" fill="#7895af">$${ymin.toFixed(2)}</text><text x="40" y="145" font-size="9" fill="#7895af">0 shares</text><text x="400" y="145" font-size="9" fill="#7895af">${xmax} shares</text></svg>`;
}
function renderDetail() {
  const target = $("#detail");
  if (!target || !detail) return;
  const c = detail.candidate,
    r = c.review,
    q = c.curve?.best,
    model = r.model_answer || r.legacy_review;
  target.innerHTML = `<div class="panel"><div class="detailhead"><div><small>CASE ${esc(c.id)} / ${esc(c.retrieval)}</small><h3>${c.a === c.b ? "同一合约：YES + NO" : r.measurement?.family==="sports"?"总分 · 买入高门槛 Under 和低门槛 Over":"A ⇒ B：NO(A) + YES(B)"}</h3></div>${pill(c.status)}</div><div class="detailgrid"><div class="detailcell"><h4>规则与逻辑证据</h4><div class="label">VERDICT / ${esc(r.reviewer)}</div><p>${esc(r.status==='proven'&&reasonText(r.reason)[0]==='其他校验未通过'?'已按规则核对 · '+(r.reason||'未保留细项'):reasonText(r.reason)[0])}</p><div class="label">反例尝试</div><p>${esc(r.counterexample_attempt || r.counterexample || model?.counterexample_attempt || model?.counterexample_attempt || "仍需完整规则审核")}</p><div class="label">前提与未决事项</div><p>${esc((r.assumptions || []).join(" "))}</p>${model ? `<details><summary>${r.replay ? "历史 AI 审核回放（不是实时调用）" : "实时模型结构化输出"}</summary><pre class="rule">${esc(JSON.stringify(model, null, 2))}</pre></details>` : ""}${[
    ["A", detail.a],
    ["B", detail.b],
  ]
    .map(
      ([leg, m]) =>
        `<details><summary>${leg} / ${esc(m.question)} · 完整规则</summary><p class="mono">ID ${esc(m.id)} · ${esc(m.version)}<br>Source: ${esc(m.resolutionSource)}<br>Fetched: ${esc(m._fetched_at || "未知")}<br>End metadata: ${esc(m.endDate)}</p><pre class="rule">${esc(m.description)}</pre><p class="rulehash">RULE SHA256 ${esc(r["rule_hash_" + leg.toLowerCase()])}</p></details>`,
    )
    .join(
      "",
    )}</div><div class="detailcell"><h4>规模、成本与支付</h4>${q ? `<p><strong class="${c.status==="positive_conditional_quote" ? "positive" : "negative"}">${money(q.net_floor)}</strong> 条件净收益 · 每腿 ${esc(q.quantity)} 份<br>实际买入与费用 ${money(q.spend)} + 缓冲 ${money(q.buffer)}<br>两腿费率 ${esc(q.fee_a.rate)} / ${esc(q.fee_b.rate)} · 共同卖盘 ${esc(q.common_depth)} 份</p><div class="label">DEPTH CURVE / 横轴份数 · 纵轴净收益美元</div>${chart(c.curve.rows)}<div class="calculator"><input id="quantity" type="number" min="0.01" step="0.01" value="20" aria-label="计算份数"><button id="calculate">计算此仓位</button></div><div class="calcresult" id="calcresult">固定采样时点重算；不代表当前可成交。</div><details><summary>逐档买入、费用、时间与支付矩阵</summary><pre class="rule">${esc(JSON.stringify(q, null, 2))}</pre></details><details><summary>原始订单簿与来源</summary><pre class="rule">${esc(JSON.stringify(detail.books, null, 2))}</pre></details>` : `<div class="empty">报价未通过<br><span class="mono">${esc(c.quote_error || r.reason)}</span><br>数据不可用不能解释为没有机会。</div>`}</div></div></div>`;
  if (q){
    const input=$('#quantity'),result=$('#calcresult'),button=$('#calculate'),record=detail;
    let generation=0;
    input.oninput=()=>{
      generation++;
      button.disabled=false;
      result.textContent='份额已更改，请重新计算。';
    };
    button.onclick=async()=>{
      const revision=++generation, quantity=input.value, context=mode;
      const current=()=>revision===generation&&result.isConnected&&mode===context&&detail===record&&input.value===quantity;
      button.disabled=true;
      result.textContent='正在按已保存的盘口复算…';
      try {
        const params=new URLSearchParams({mode:context,run:record.run_id,id:c.id,version:record.version,quantity});
        const x=await api('/api/quote?'+params.toString());
        if(!current())return;
        if(x.version!==record.version||Number(x.quote.quantity)!==Number(quantity))throw Error('saved_quote_changed');
        const clock=x.time_source==='two_recorded_ages'?'按双腿记录还原决策时点':'历史决策时点';
        result.textContent=`${x.quote.quantity}份 / 资金 ${money(x.quote.capital)} / 条件净收益 ${money(x.quote.net_floor)} · ${fmt(x.sampled_at)} ${clock}`;
      } catch (e) {
        if(!current())return;
        result.textContent=({saved_quote_changed:'本轮已更新，请重新打开组合再计算。',
          saved_quote_time_unknown:'未留存完整决策时间，无法复算。',saved_quote_time_mismatch:'两腿时间证据不一致，无法复算。',
          saved_book_changed:'历史盘口与原记录不一致，无法复算。'})[e.message]||'未通过「'+reasonText(e.message)[0]+'」 · '+e.message;
      } finally {
        if(revision===generation)button.disabled=false;
      }
    };
  }
}
function renderTimeline() {
  const r = state.run;
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>本轮执行记录</h2><small>${esc(r.id)}</small></div><div class="researchnote">本轮实际运行 ${esc(r.duration_seconds)} 秒 · ${r.catalog_count} 份目录合约 · ${r.quote_attempts} 组盘口校验。${mode === "demo" ? "演示使用固定逻辑时钟；墙上时间只记录程序运行。" : "这是短时前瞻采样，没有历史订单簿回测或长期绩效推断。"}</div><div class="panel">${state.timeline.map((e) => `<div class="timeline-item"><span class="mono">${esc(new Date(e.at * 1000).toLocaleTimeString("zh-CN", { hour12: false }))}</span><b>${esc(e.stage)}</b><details><summary>查看此步骤证据</summary><pre>${esc(JSON.stringify(e.body, null, 2))}</pre></details></div>`).join("")}</div><details><summary>执行错误 / 保留所有阻塞原因</summary><pre class="rule">${esc(JSON.stringify(r.execution_errors, null, 2))}</pre></details>`;
}
document.querySelectorAll("[data-tab]").forEach(
  (b) =>
    (b.onclick = () => {
      tab = b.dataset.tab;
      filter = "";
      render();
      if (tab === "research" && rows().length) choose(rows()[0].id);
    }),
);
$("#closeSheet").onclick = () => $("#sheet").close();
$("#sheet").onclose = () => {
  if($("#sheet").open)return;
  $("#sheetBody").replaceChildren();
  if(tab==='discovery')detail=null;
  render();
  refresh();
};
function switchMode(nextMode) {
  if (mode === nextMode) return;
  mode = nextMode;
  history.replaceState(null, '', '?mode=' + mode);
  state = null;
  readError = null;
  activeRead?.controller.abort();
  dailyRead?.abort();
  activeRead = dailyRead = null;
  selected = null;
  detail = null;
  listFilter = "all";
  $("#demoMode").classList.toggle("active", mode === "demo");
  $("#liveMode").classList.toggle("active", mode === "live");
  for (const id of ["decision", "metrics", "workspace"]) $("#" + id).replaceChildren();
  $("#tools").hidden = true;
  $("#notice").hidden = false;
  $("#notice").textContent = mode === "demo" ? "正在读取合成演示…" : "正在读取真实研究库…";
  if ($("#sheet").open) $("#sheet").close();
  refresh();
}
$("#demoMode").onclick = () => switchMode("demo");
$("#liveMode").onclick = () => switchMode("live");
async function scanOnce() {
  try {
    await api("/api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Lab-Action": "1" },
      body: "{}",
    });
    mode = "live";
    state = null;
    selected = null;
    detail = null;
    toast("已排入公开行情扫描。不会模拟下单。");
    refresh();
  } catch (e) {
    toast(actionMessage(e));
  }
};
$("#export").onclick = async () => {
  try {
    const x = await api(
      mode === "live" && state.forward && ["overview","relations"].includes(tab)
        ? "/api/forward"
        : "/api/export?mode=" + mode,
    );
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(x, null, 2)], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "implication-lab-" + mode + ".json";
    a.click();
    URL.revokeObjectURL(url);
  } catch (e) {
    toast(e.message);
  }
};
window.addEventListener("DOMContentLoaded",()=>refresh());
setInterval(()=>{if(!document.hidden)refresh();},15000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh();});

function duration(seconds) {
  const x = Math.max(0, Math.floor(n(seconds)));
  if (x >= 86400)
    return `${Math.floor(x / 86400)} 天 ${Math.floor((x % 86400) / 3600)} 小时`;
  if (x >= 3600)
    return `${Math.floor(x / 3600)} 小时 ${Math.floor((x % 3600) / 60)} 分`;
  return `${Math.floor(x / 60)} 分 ${x % 60} 秒`;
}
function studyEnded(f) {
  return (
    !!f?.status?.end_at &&
    Date.parse(f.status.end_at) <= Date.now() &&
    f.status.running === false
  );
}
function runningStatus(f) {
  if (!f) return { label: "未启动研究", tone: "muted" };
  if (studyEnded(f)) return { label: "本期研究已结束", tone: "muted" };
  if (!f.status?.responsive)
    return { label: "采集已暂停或心跳中断", tone: "negative" };
  if (f.stream?.state === "heartbeat_stale")
    return { label: "行情心跳已过期，正在恢复", tone: "warning" };
  if (f.stream?.state !== "connected")
    return { label: "正在连接行情", tone: "warning" };
  return { label: "正在采集行情", tone: "positive" };
}
function reasonText(reason) {
  const s = String(reason || "");
  if(s==='not_sampled_in_this_round')return ['本轮未取价','这个方向没有进入本轮盘口请求，无法判断成本或收益。'];
  if(s==='model_budget_exhausted')return ['本轮无可用模型审核名额','不能把缺少模型审核视为否定结论。'];
  if(s==='historical_AI_review_replay_not_live_AI')return ['历史模型回执待复核','此次没有发起新模型审核。'];
  if(s==='common_observations_and_nested_thresholds')return ['同一观测口径下门槛嵌套','须另核规则例外和澄清。'];
  if(s==='same_month_low_and_nested_thresholds')return ['同一月份的低价门槛嵌套','触及更低门槛时也触及较高门槛。'];
  if(s==='same_noon_close_and_nested_thresholds')return ['同一中午收盘价的门槛嵌套','须另核规则例外和澄清。'];
  if(s==='discretionary_replacement_source')return ['备用数据源有裁量空间','暂不能确认为同一口径。'];
  if(s==='extra_A_interval_requires_complete_original_exchange_history')return ['缺少额外观察区间的历史行情','需核实较早时段是否已经触及。'];
  if(s==='predicate_source_metric_or_threshold_mismatch')return ['来源、指标或门槛不匹配','这两个合约不可直接推导。'];
  if(['weaker_predicate_does_not_imply_stronger','lower_threshold_does_not_imply_higher','higher_low_does_not_imply_lower'].includes(s))return ['门槛方向无法推出','满足较宽条件时，仍可能不满足较严格条件。'];
  if(s==='verified_shared_predicate_and_nested_cutoffs')return ['相同结算条件下，较严格门槛蕴含较宽松门槛','完整规则下已核对共同的判定条件与门槛方向。'];
  if(s==='identical_explicit_full_rules_and_resolution_parameters')return ['完整规则和结算参数相同','两次结算使用相同事件条件。'];
  if(s==='specific_event_implies_general')return ['特定事件满足更广的条件','已核对完整规则、观察区间和结算来源。'];
  if(s==='general_does_not_imply_specific')return ['反过来不成立','一般条件可以单独发生。'];
  if (s.includes("pinned_rules") || s.includes("rules_changed"))
    return ["规则变化，暂停复核", "规则或澄清已变化，旧证明不能继续用于报价。"];
  if (s.includes("stream_heartbeat_stale"))
    return [
      "行情心跳过期",
      "采集进程仍在运行，但连接没有近期消息；恢复完整盘口前暂停报价。",
    ];
  if (s.includes("stale_market_metadata"))
    return ["合约信息待刷新", "规则、费用或交易约束超过允许的更新时间。"];
  if (s.includes("stale_book"))
    return ["盘口太旧", `有盘口时间超过 ${n(state?.run?.config?.max_book_age_seconds??30)} 秒，暂时无法确认深度。`];
  if (s.includes("asynchronous_books"))
    return [
      "两腿不同步",
      `两个盘口标记的时间或本地接收时间相差超过 ${n(state?.run?.config?.max_book_skew_seconds??2)} 秒。价差可能还在，需要重新确认。`,
    ];
  if (s==='no_feasible_size:')return ['没有合规规模，原记录未列明细','查看首次返回的卖盘，并核对份额上限与起订要求。'];
  if (s.includes("below_minimum_cash") && s.includes("over_budget"))
    return [
      "最小订单与预算冲突",
      "满足便宜一腿的最低金额后，整组成本可能超过单笔预算。",
    ];
  if (s.includes("below_minimum_cash"))
    return ["未满足最低订单金额", "现有规模无法满足两腿各自的最低金额要求。"];
  if (s.includes("below_minimum_shares"))
    return ["未满足最低份额", "至少一腿的份额小于该合约允许的最小订单。"];
  if (s.includes("waiting_for_full") || s.includes("book_missing"))
    return ["等待完整盘口", "连接建立或恢复后，需要收到完整快照才开始计算。"];
  if (s.includes("empty_ask") || s.includes("insufficient_ask"))
    return ["卖盘深度不足", "没有足够的实际卖盘供两腿同量买入。"];
  if (s.includes("over_budget"))
    return ["超过单笔预算", "这笔组合的资金占用超过预设上限。"];
  if (s.includes("request_latency"))
    return ["取样延迟过高", "请求耗时超过限制，行情可能已经变化。"];
  if (s.includes("no_positive"))
    return [
      "报价有效，但成本不划算",
      "扣除费用与缓冲后，组合没有正的条件净收益。",
    ];
  if (s.includes("A_observation_interval_subset"))
    return [
      "高门槛事件包含在低门槛事件中",
      "同一价格来源、价格定义和有效观察区间内，高门槛触及会同时满足低门槛。",
    ];
  if (!s) return ["尚无计算结果", "等待规则和盘口证据。"];
  return ["其他校验未通过", "展开原始证据可查看具体原因。"];
}
function emptyPanel(title, text) {
  return `<div class="panel empty"><h3>${esc(title)}</h3><p>${esc(text)}</p></div>`;
}
function portfolioSource() {
  return mode === "live" && state?.forward && !state?.run?.discovery
    ? {
        trades: state.forward.trades || [],
        accounts: state.forward.accounts || [],
        forward: true,
      }
    : {
        trades: state?.trades || [],
        accounts: state?.accounts || [],
        forward: false,
      };
}
function renderDecision(f) {
  let title,
    text,
    tone = "neutral",
    kicker = "研究结论";
  if (mode === "demo") {
    kicker = "教学演示 / 合成数据";
    title = "先看懂流程，再判断有没有收益。";
    text =
      "示例展示“发现关系 → 计算成本 → 两腿模拟成交”。其中一条腿可能只成交一部分，理论支付保证也会随之改变。";
  } else if (f) {
    if (studyEnded(f)) {
      title = "本期观察窗口已结束。";
      text =
        f.positive_observations > 0
          ? `记录过 ${f.positive_observations} 次条件正收益报价、${f.paper_trades} 笔模拟记录；成交和结算结果分别核查，不能据此认定真实盈利。`
          : "本期覆盖与约束下没有合格的正收益报价，也没有模拟成交。以下是冻结结果，窗口不会自动延长；数据缺口不代表全市场没有机会。";
    } else if (f.positive_observations > 0) {
      title = `记录到 ${f.positive_observations} 次正收益报价。`;
      text =
        "这是采样时点的条件报价，还需要双腿成功成交与一致结算；不能据此认定已经赚钱。";
      tone = "positive";
    } else if (f.valid_observations > 0) {
      title = "有效报价中，暂未发现正收益组合。";
      text =
        "已有报价通过完整检查，但费用和缓冲后的成本仍不划算。系统继续观察，不会为了产生交易而买入。";
    } else {
      title = "还没有报价通过全部检查。";
      text =
        "目前不能确认可执行的套利。先解决盘口时效、同步和最小订单限制；这与证明“市场没有机会”是两回事。";
    }
    if (!studyEnded(f) && !f.status?.responsive)
      text =
        "采集当前没有近期心跳；下面展示的是已保存的研究记录。恢复采集后，新的有效样本才会继续增加。";
  } else {
    title = "还没有持续研究记录。";
    text =
      "这里会先回答：是否在运行、报价能否成交、是否真的盈利。你也可以切换到演示数据，了解完整流程。";
  }
  $("#decision").innerHTML =
    `<div class="decision-card ${tone}"><div><span class="eyebrow">${kicker}</span><h2>${esc(title)}</h2><p>${esc(text)}</p></div><div class="decision-mark" aria-hidden="true">∴</div></div>`;
}
function renderDiscovery() {
  const r = state.run,
    d = state.discovery_live || r?.discovery,
    c = d?.catalog;
  if (!d || mode === "demo") {
    $("#workspace").innerHTML = emptyPanel(
      "持续发现新的合约与关系",
      mode === "demo"
        ? "合成演示用于理解计算与执行。扫描与审核档案中可查看演示案例。"
        : "请在发现页开始扫描。",
    );
    return;
  }
  const ai = state.ai_connection || r.ai;
  const labels = {
    unreviewed: "等待审核",
    needs_review: "规则 / 模型待审核",
    needs_human_review: "模型假设待独立确认",
    needs_evidence: "需要历史或外部证据",
    rejected: "已拒绝",
    proven: "规则已证明（仍需报价）",
  };
  const cross = r.candidates.filter((x) => x.a !== x.b);
  $("#workspace").innerHTML =
    `<div class="overview-grid"><section class="panel padded"><h2>发现漏斗 · 跨市场关系单独统计</h2><p class="smallcopy muted">以下队列按方向和规则版本去重；同合约 YES＋NO 基准不计入跨市场关系。检索分组不代表独立盈利机会。</p><dl class="fact-list">${d.cross_market_queue_counts.map((x) => `<div><dt>${esc(labels[x.status] || x.status)}</dt><dd>${x.count}</dd></div>`).join("")}</dl><p class="smallcopy">本轮选择 ${r.coverage.semantic_pairs_reviewed} 对跨市场关系、${r.coverage.baselines} 个基准；${r.quote_attempts} 次盘口检查，${r.valid_quotes} 次通过，${r.positive_snapshot_quotes} 次正收益。</p>${r.proof_corrections ? `<p class="negative">旧扫描中 ${r.proof_corrections.withdrawn.length} 条关系证明已撤回，相关报价已从上方有效与正收益统计排除。原始规则、盘口与扫描记录保留；撤回不等于已证明不蕴含。</p>` : ""}<p class="smallcopy muted">${r.coverage.queue_admission_deferred ? `队列容量限制另延后 ${r.coverage.queue_admission_deferred} 个候选。` : ""}待审核不能解释为关系不成立。通用文字规则尚不能自动授权交易。</p></section><section class="panel padded"><h2>目录覆盖是否真的增加？</h2><dl class="fact-list"><div><dt>本轮目录返回</dt><dd>${c.page_rows_this_scan} 条 / ${c.pages_this_scan} 页</dd></div><div><dt>本轮新增合约 ID</dt><dd>${c.new_market_ids}</dd></div><div><dt>本轮规则变化</dt><dd>${c.changed_rule_ids}</dd></div><div><dt>从上轮游标继续</dt><dd>${c.started_from_saved_cursor ? "是" : "否，本轮从目录开头开始"}</dd></div><div><dt>完成目录遍历次数</dt><dd>${c.cycles_completed}</dd></div><div><dt>最近扫描结束</dt><dd>${esc(fmt(r.finished_at))}</dd></div></dl><p class="smallcopy muted">保留最近 ${c.retained_markets} 份规则，上限 ${c.pool_limit}。目录会变化，这不是同时覆盖全部市场的快照；到页尾后下一轮才回到开头。</p><p class="smallcopy">AI：${ai.provider === "codex_cli" ? "本机 Codex / " : ""}${ai.configured ? "已接入，模型意见仍需复核" : "未接入，通用规则进入待审核队列"} · 保存的扫描调用 ${r.ai.calls_this_scan} 次。${ai.last_success ? ` 最近模型成功审核 ${esc(fmt(ai.last_success.at))}。` : ""}</p>${r.catalog_errors.length ? `<p class="negative">目录错误：${esc(r.catalog_errors.join("; "))}</p>` : ""}</section></div><section class="panel padded"><div class="sectionhead"><h2>本轮跨市场候选 · 点击核查完整规则</h2><span class="muted smallcopy">最多展示 12 条，完整记录在审核档案</span></div><div class="reason-list">${
      cross
        .slice(0, 12)
        .map(
          (x) =>
            `<div class="reason-item"><b>${esc(x.question_a)}</b><p>⇒ ${esc(x.question_b)}</p><p>${pill(x.status)} · ${esc(x.retrieval)}</p><button data-discovery-review="${esc(x.id)}">核查规则与决策 →</button></div>`,
        )
        .join("") ||
      '<div class="empty">本轮没有检索到跨市场候选；不能用基准策略充数。</div>'
    }</div></section>`;
  document.querySelectorAll("[data-discovery-review]").forEach(
    (button) =>
      (button.onclick = () => {
        const c = r.candidates.find(
          (x) => x.id === button.dataset.discoveryReview,
        );
        tab = "research";
        archiveTab =
          c.review.status === "proven" ? "opportunities" : "rejected";
        render();
        choose(c.id);
      }),
  );
  $("#workspace").insertAdjacentHTML(
    "beforeend",
    `<section class="panel padded"><h2>完整跨市场队列 · 包括未被本轮选中的候选</h2><div class="controls"><select id="discoveryFilter" aria-label="队列状态">${[
      ["unreviewed", "等待审核"],
      ["needs_review", "需要规则或模型审核"],
      ["needs_evidence", "需要额外证据"],
      ["needs_human_review", "模型假设待确认"],
      ["proven", "规则已证明"],
      ["rejected", "已拒绝"],
      ["", "全部状态"],
    ]
      .map(
        ([v, t]) =>
          `<option value="${v}" ${v === discoveryFilter ? "selected" : ""}>${t}</option>`,
      )
      .join(
        "",
      )}</select><button id="queuePrevious">上一页</button><button id="queueNext">下一页</button></div><p id="queueCount" class="muted smallcopy"></p><div id="queueRows" class="reason-list"></div><div id="queueDetail"></div></section>`,
  );
  $("#discoveryFilter").onchange = () => {
    discoveryFilter = $("#discoveryFilter").value;
    discoveryOffset = 0;
    loadDiscoveryQueue();
  };
  $("#queuePrevious").onclick = () => {
    discoveryOffset = Math.max(0, discoveryOffset - 20);
    loadDiscoveryQueue();
  };
  $("#queueNext").onclick = () => {
    discoveryOffset += 20;
    loadDiscoveryQueue();
  };
  loadDiscoveryQueue();
}
async function loadDiscoveryQueue() {
  const sourceMode = mode,
    requestedFilter = discoveryFilter,
    requestedOffset = discoveryOffset;
  try {
    const q = await api(
      `/api/discovery/queue?mode=${mode}&status=${encodeURIComponent(discoveryFilter)}&offset=${discoveryOffset}`,
    );
    if (
      tab !== "queue" ||
      mode !== sourceMode ||
      discoveryFilter !== requestedFilter ||
      discoveryOffset !== requestedOffset ||
      !$("#queueRows")
    )
      return;
    $("#queueCount").textContent = q.rows.length
      ? `共 ${q.total} 对 · 当前 ${q.offset + 1}–${q.offset + q.rows.length}`
      : `共 ${q.total} 对 · 此页没有候选（不表示没有市场机会）`;
    $("#queuePrevious").disabled = discoveryOffset === 0;
    $("#queueNext").disabled = q.offset + q.rows.length >= q.total;
    $("#queueRows").innerHTML =
      q.rows
        .map(
          (x) =>
            `<div class="reason-item"><b>${esc(x.question_a)} ⇒ ${esc(x.question_b)}</b><p>${pill(x.status)} · ${esc(x.kind)}</p><button data-queue-key="${esc(x.key)}">完整冻结规则与审核证据</button></div>`,
        )
        .join("") || '<p class="muted">此状态下没有候选。</p>';
    document.querySelectorAll("[data-queue-key]").forEach(
      (button) =>
        (button.onclick = async () => {
          try {
            const value = await api(
              `/api/discovery/detail?mode=${sourceMode}&key=${encodeURIComponent(button.dataset.queueKey)}`,
            );
            if (
              tab !== "queue" ||
              mode !== sourceMode ||
              !$("#queueDetail")
            )
              return;
            $("#queueDetail").innerHTML =
              `<details open><summary>保存的完整规则与审核记录 · 不是当前可成交报价</summary><pre class="rule">${esc(JSON.stringify(value, null, 2))}</pre></details>`;
          } catch (e) {
            toast(e.message);
          }
        }),
    );
  } catch (e) {
    if (tab === "queue") toast("候选队列：" + e.message);
  }
}
function renderOverview() {
  const f = state.forward,
    r = state.run,
    source = portfolioSource();
  if (mode === "live" && f) {
    const counts = f.counts
      .filter((c) => c.status !== "valid")
      .sort((a, b) => b.count - a.count);
    const total = counts.reduce((a, c) => a + c.count, 0),
      top = counts[0];
    const lastValid = f.latest_rows.filter((x) => x.status === "valid").length;
    $("#workspace").innerHTML =
      `<div class="overview-grid"><section class="panel padded"><div class="sectionhead"><h2>${studyEnded(f) ? "本期为何没有交易？" : "为什么还不能交易？"}</h2><span class="muted smallcopy">累计受阻 ${total} 次</span></div><p class="smallcopy muted">一次检查只记录一个主要拦截原因，以下是历史检查次数。</p><div class="reason-list">${
        counts
          .slice(0, 5)
          .map((c) => {
            const [title, desc] = reasonText(c.reason);
            return `<div class="reason-item"><div><b>${esc(title)}</b><span class="mono">${c.count} 次 · ${Math.round((c.count / Math.max(total, 1)) * 100)}%</span></div><progress max="${Math.max(total, 1)}" value="${c.count}" aria-label="${esc(title)}"></progress><p>${esc(desc)}</p></div>`;
          })
          .join("") || '<div class="empty">还没有受阻记录，等待采样。</div>'
      }</div></section><section class="panel padded"><div class="sectionhead"><h2>这次研究积累了多少证据？</h2></div><div class="coverage-number">${duration(f.observed_sampling_seconds)}</div><p class="muted smallcopy">经心跳复核的连接观测 · 中断与休眠空档不计入</p>${f.coverage_audit?.excluded_seconds > 0 ? `<p class="smallcopy muted">连接复核另排除 ${duration(f.coverage_audit.excluded_seconds)} 的过期心跳或跨连接区间，原始计数保留在导出记录中。</p>` : ""}<dl class="fact-list"><div><dt>首个样本</dt><dd>${esc(fmt(f.first_sample_at))}</dd></div><div><dt>最近样本</dt><dd>${esc(fmt(f.latest_sample_at))}</dd></div><div><dt>每轮间隔</dt><dd>${esc(f.sampling_interval_seconds || "—")} 秒</dd></div><div><dt>最新一轮有效报价</dt><dd>${lastValid} / ${f.pairs} 对</dd></div><div><dt>本期截止</dt><dd>${esc(fmt(f.status.end_at))}</dd></div></dl><div class="callout">${esc(studyEnded(f) ? "本期观察窗口已经结束，记录保持冻结，不需要为这一期继续运行采集进程。历史数据仍保存在原来的位置。" : state.deployment?.location === "cloud" ? "此页面由云端服务提供。实际采集状态以心跳和样本时间为准。" : "当前在你的电脑运行。关机或休眠会中断；云端迁移完成前仍需保持电脑运行。")}</div></section></div><section class="panel padded next-step"><span class="smallcaps">下一步关注</span><h3>${esc(top ? reasonText(top.reason)[0] : "积累有效报价")}</h3><p>先提升有效报价覆盖，再比较保守与宽松情景的双腿成交。15 对关系属于同一个 BTC 事件家族，不能当成 15 个独立盈利样本。</p><button id="goRelations" class="primary">查看 ${f.pairs} 对关系 →</button></section><details class="advanced"><summary>最小订单假设与 AI 接入状态</summary><p>主结果同时检查 CLOB 最低份额与 Gamma 最低金额。仅份额敏感性分析记录过 ${f.shares_only_shadow_positive_observations} 次正收益报价，但禁止进入模拟交易；金额最低的实际接受条件仍待核实。</p><p>当前关系使用完整规则和数值证明，不依赖实时模型。还没有证明 AI 带来了额外可执行收益。</p></details>`;
    $("#goRelations").onclick = () => {
      tab = "relations";
      render();
    };
  } else {
    const trades = source.trades;
    $("#workspace").innerHTML =
      `<div class="overview-grid"><section class="panel padded"><h2>${mode === "demo" ? "一个容易理解的例子" : "如何开始看懂研究结果"}</h2><div class="lesson"><p><b>A：</b>BTC 在截止前触及 15 万美元。</p><p><b>B：</b>BTC 在同一来源和有效时间内触及 10 万美元。</p><p>如果 A 成立，B 也一定成立。因此，同量买入“NO(A)”和“YES(B)”，在规则一致的正常二元结算下，每对最低支付 1 美元。</p><p class="callout">只有买入两腿的实际总成本（含费用和缓冲）低于 1 美元，而且两腿都能成交，才可能形成套利。</p></div><button id="goExplanation" class="textbutton">查看三种结算情况 →</button></section><section class="panel padded"><h2>${mode === "demo" ? "演示里发生了什么？" : "从哪里看真实结果？"}</h2>${mode === "demo" ? `<p>演示生成 ${trades.length} 笔独立情景模拟记录。宽松情景完成配对并作合成结算，保守情景留下未配对份额。</p><p>这些结果解释程序行为，不能作为真实市场盈利证据。</p><button id="goPortfolio" class="primary">看看模拟账户 →</button>` : "<p>云端或本机采集启动后，这里会展示真实的研究进度。单次扫描历史可以在“扫描与审核档案”中查看。</p><p>没有真实行情记录时，不会借用演示数据填充研究结果。</p>"}</section></div>`;
    $("#goExplanation").onclick = showExplanation;
    if ($("#goPortfolio"))
      $("#goPortfolio").onclick = () => {
        tab = "portfolio";
        render();
      };
  }
}
function renderRelations() {
  const f = state.forward;
  if (!f || mode !== "live") {
    $("#workspace").innerHTML = emptyPanel(
      "这是固定真实关系组的监测页",
      "切换到真实行情后查看；演示案例可在扫描与审核档案中检查。",
    );
    return;
  }
  const by = new Map(f.latest_rows.map((r) => [r.pair, r])),
    stats = new Map(f.per_pair.map((r) => [r.pair, r]));
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>${f.pairs} 对已审核的包含关系</h2><small>最新采样 ${esc(fmt(f.latest_sample_at))}</small></div><p class="muted smallcopy">同一 Binance BTC/USDT 一分钟最高价规则；观察区间满足包含关系。点击一行查看完整规则与盘口依据。</p><div class="panel tablewrap relation-table"><table><thead><tr><th>如果高门槛触及 → 低门槛也触及</th><th>最新检查</th><th>有效 / 累计检查</th><th>此轮条件净收益</th></tr></thead><tbody>${f.relations
      .map((c) => {
        const row = by.get(c.id),
          stat = stats.get(c.id);
        const valid = row?.status === "valid";
        return `<tr class="clickable ${pairSelected === c.id ? "selected" : ""}" data-pair="${esc(c.id)}" tabindex="0"><td><b>$${n(c.threshold_a).toLocaleString()} → $${n(c.threshold_b).toLocaleString()}</b><span class="subquestion">买入高门槛 NO + 低门槛 YES</span></td><td><span class="pill ${valid ? "green" : "amber"}">${esc(valid ? (row.decision === "positive_conditional_quote" ? "采样时点有正收益" : "有效，但无正收益") : reasonText(row?.reason)[0])}</span></td><td class="mono">${stat?.valid || 0} / ${stat?.observations || 0}</td><td>${valid ? money(row.best.net_floor) : '<span class="muted">尚不能计算</span>'}</td></tr>`;
      })
      .join("")}</tbody></table></div><div id="pairDetail"></div>`;
  document.querySelectorAll("[data-pair]").forEach((el) => {
    const open = () => choosePair(el.dataset.pair);
    el.onclick = open;
    el.onkeydown = (e) => {
      if (e.key === "Enter") open();
    };
  });
  if (pairDetail && pairSelected) renderPairDetail();
}
async function choosePair(id) {
  try {
    pairDetail = await api(
      `/api/forward/detail?pair=${encodeURIComponent(id)}`,
    );
    pairSelected = id;
    renderRelations();
  } catch (e) {
    toast("证据暂不可读：" + e.message);
  }
}
function renderPairDetail() {
  const x = pairDetail,
    c = x.relationship,
    o = x.observation,
    q = o.best;
  const [reason, description] = reasonText(o.reason || o.decision);
  $("#pairDetail").innerHTML =
    `<div class="panel"><div class="detailhead"><div><small>单个样本的核查 · ${esc(fmt(o.at))}</small><h3>$${n(c.threshold_a).toLocaleString()} ⇒ $${n(c.threshold_b).toLocaleString()}</h3></div><span class="pill">${esc(o.status === "valid" ? "报价检查通过" : reason)}</span></div><div class="detailgrid"><div class="detailcell"><h4>为什么这条关系成立？</h4><p>如果同一个 Binance BTC/USDT 一分钟价格最高值达到 $${n(c.threshold_a).toLocaleString()}，它也达到 $${n(c.threshold_b).toLocaleString()}。程序同时核查 A 的观察区间包含在 B 的区间内。</p><p class="muted smallcopy">该结论以冻结规则、一致正常二元结算、没有尚未收录的实质澄清为前提。</p><details><summary>查看两份完整规则</summary>${["a", "b"].map((k) => `<h4>${k.toUpperCase()} · ${esc(x.frozen_markets[k].question)}</h4><pre class="rule">${esc(x.frozen_markets[k].description)}</pre>`).join("")}</details></div><div class="detailcell"><h4>为什么现在${q ? "能计算报价" : "不能生成交易计划"}？</h4>${q ? `<p>每腿 ${esc(q.quantity)} 份，总资金（含缓冲）${money(q.capital)}；条件净收益 ${money(q.net_floor)}。</p><p>这是保存采样时点的报价，不是当前可成交承诺。</p>` : `<p><b>${esc(reason)}</b></p><p>${esc(description)}</p><p>报价检查未通过，因此净收益与可成交规模保持未知。</p>`}<details><summary>查看最小订单与采样时间</summary><div class="fact-list">${["a", "b"].map((k) => `<p>${k.toUpperCase()} 腿：最低 ${esc(x.books[k]?.raw.min_order_size || "未知")} 份；Gamma 最低金额 ${money(x.frozen_markets[k].orderMinSize)}<br>交易所更新 ${esc(fmt(o.evidence?.["exchange_" + k]))}<br>本地收到 ${esc(fmt(o.evidence?.["received_" + k]))}</p>`).join("")}</div></details></div></div><details class="advanced padded"><summary>原始证据（高级核查）</summary><pre class="rule">${esc(JSON.stringify(x, null, 2))}</pre></details></div>`;
}
function renderPortfolio() {
  const source = portfolioSource(),
    trades = source.trades;
  const scenarios = [
    ["conservative", "保守情景", "只允许使用可见深度的 50%"],
    ["lenient", "宽松情景", "允许使用可见深度的 100%"],
  ];
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>${source.forward ? "持续研究的模拟账户" : "模拟账户"}</h2><span class="pill">两个情景分别记账</span></div><div class="accountgrid">${scenarios
      .map(([key, label, desc]) => {
        const a = source.accounts.find((a) => a.id.endsWith(key)),
          ts = trades.filter((t) => t.scenario === key),
          pending = ts.filter(
            (t) => !["settled_demo", "canceled_unfilled"].includes(t.status),
          );
        return `<section class="panel account"><h3>${label}</h3><p class="muted smallcopy">${desc} · ${ts.length} 笔模拟记录</p><div class="numbers"><div><small>可用模拟资金</small><strong>${a ? money(a.available_cash) : source.forward && state.forward.paper_initial_capital ? money(state.forward.paper_initial_capital) : "—"}</strong></div><div><small>已实现收益${mode === "demo" ? "（合成结算）" : ""}</small><strong>${money(ts.length && ts.every(t=>t.realized_pnl!=null) ? ts.reduce((a, t) => a + n(t.realized_pnl), 0) : null)}</strong></div><div><small>未结算资金占用</small><strong>${money(a && pending.every(t=>t.cash_spent!=null) ? pending.reduce((a, t) => a + n(t.cash_spent), 0) : null)}</strong></div><div><small>未配对份额</small><strong>${(a || pending.length) && pending.every(t=>t.unhedged_shares!=null) ? number(pending.reduce((a,t)=>a+n(t.unhedged_shares),0))+' 份' : "—"}</strong></div></div><p class="smallcopy muted">${!a ? "当前数据源没有此情景的账户记录。" : "待结算支付和估值不会记成已实现利润。"}</p></section>`;
      })
      .join(
        "",
      )}</div><div class="callout">没有符合条件的正收益报价时，模拟器不会强行交易。部分成交后，两腿未配对的份额仍承担价格风险；两个情景的收益不能相加当成一个组合。</div>${trades.length ? `<div class="panel tablewrap"><table><thead><tr><th>成交情景</th><th>A / B 成交份额</th><th>买入成本</th><th>待结算最低支付</th><th>已实现</th><th>状态与证据</th></tr></thead><tbody>${trades.map((t) => `<tr><td>${t.scenario === "conservative" ? "保守" : "宽松"}</td><td>${esc(t.fills_a.filled)} / ${esc(t.fills_b.filled)}</td><td>${money(t.cash_spent)}</td><td>${money(t.conditional_pending_payout_floor)}</td><td>${money(t.realized_pnl)}</td><td><details><summary>${esc({ pending_resolution: "等待结算", unhedged_partial: "部分成交，存在敞口", canceled_unfilled: "未成交，已取消", settled_demo: "演示已结算" }[t.status] || t.status)}</summary><p>最近估值 ${money(t.mark_pnl)} · ${esc(fmt(t.mark_at))}</p><pre class="rule">${esc(JSON.stringify(t, null, 2))}</pre></details></td></tr>`).join("")}</tbody></table></div>` : emptyPanel("还没有生成模拟成交", "这是正常的研究结果：先通过规则和可成交报价检查，才会尝试模拟交易。")}`;
}
function showExplanation() {
  const explanation =
    `<section class="panel padded lesson"><span class="eyebrow">一分钟理解策略</span><h2>为什么是 NO(A) + YES(B)？</h2><p>假设 A 是“触及 15 万美元”，B 是“触及 10 万美元”。同一来源、符合包含关系的观察时间内，A 发生必然意味着 B 发生。</p><table><thead><tr><th>A 发生？</th><th>B 发生？</th><th>NO(A) + YES(B) 每对支付</th></tr></thead><tbody><tr><td>否</td><td>否</td><td>$1 + $0 = $1</td></tr><tr><td>否</td><td>是</td><td>$1 + $1 = $2</td></tr><tr><td>是</td><td>是</td><td>$0 + $1 = $1</td></tr></tbody></table><p class="callout">如果出现“A 是、B 否”，支付会是 $0。这就是为什么必须先严格证明包含关系，不能用“两个事件通常相关”代替。</p><p>理论上每对最低支付 $1，不代表一定盈利。买入总成本必须足够低，两腿必须都能按计划成交，还要满足费用、最小订单、数据时效和结算前提。</p><button id="backOverview" class="primary">回到研究总览</button></section>`;
  sheet(explanation);
  $("#backOverview").onclick = () => $("#sheet").close();
}
$("#explain").onclick = showExplanation;
