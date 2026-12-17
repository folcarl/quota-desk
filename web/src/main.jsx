import React, {useState} from "react"
import {createRoot} from "react-dom/client"
import {Button, ConfigProvider, Select, Watermark, Alert} from "antd"
import {CalendarOutlined, ArrowRightOutlined, ReloadOutlined, ApartmentOutlined, CheckOutlined} from "@ant-design/icons"
import "./style.css"

const profiles = ["林遥 · T-021", "陈予 · T-032"]
const label = i => "C" + String(i + 1).padStart(2, "0")
const empty = {open_quota: 5, booked: 0, cancelled: 0, created_events: 0, cancelled_events: 0}
const today = () => new Intl.DateTimeFormat("sv-SE", {timeZone: "Asia/Shanghai"}).format(new Date())

async function api(path, token, body) {
  const headers = {"Content-Type":"application/json"}
  if (token) headers.Authorization = "Bearer " + token
  const r = await fetch("/api/v1/" + path, {
    method: body ? "POST" : "GET", headers,
    body: body ? JSON.stringify(body) : undefined, cache: "no-store"
  })
  const result = await r.json()
  if (!r.ok && result.code !== "FULL") throw Error(result.code || "NETWORK")
  return result
}

function Desk() {
  const [who, operator] = useState(profiles[0])
  const [rows, setRows] = useState([])
  const [fixture, setFixture] = useState(null)
  const [summary, update] = useState(empty)
  const [busy, lock] = useState(false)
  const [error, warn] = useState("")
  const [choice, pick] = useState(null)
  const [events, log] = useState([])
  const total = rows.filter(r => r.status === "booked").length
  const full = rows.filter(r => r.status === "full")
  const row = choice != null ? rows[choice] : undefined
  const note = msg => log(old => [msg,...old].slice(0,3))

  async function run(task) {
    lock(true)
    warn("")
    try {await task()}
    catch (e) {warn("本轮数据可能不完整，请重新开始。" + e.message)}
    finally {lock(false)}
  }
  async function reserve(f, i) {
    const result = await api("bookings",f.token,{
      station_id:f.station_id, candidate_id:f.candidates[i].id, request_id:crypto.randomUUID()
    })
    return {i, status:result.code === "FULL" ? "full" : "booked", id:result.booking?.id}
  }
  async function start() {
    const f = await api("demo/fixtures",null,{})
    const next = await Promise.all(f.candidates.slice(0,50).map((_,i) => reserve(f,i)))
    const ledger = await api("demo/ledger", f.token)
    const booked = next.filter(o => o.status === "booked")
    if (ledger.booked !== 5 || booked.length !== 5) throw Error("COUNTS")
    setFixture(f)
    update(ledger)
    setRows(next)
    pick(booked[0].i)
    log(["已核对记录与事件，余额为 " + ledger.open_quota, "50 人提交，5 人预约成功", "导入 100 行，按令牌去重后 80 人"])
  }
  async function change() {
    const next = rows.slice()
    let msg
    if (row.status === "booked") {
      await api("bookings/" + row.id + "/cancel",fixture.token,{})
      next[choice] = {...row, status:"cancelled"}
      msg = label(choice)+" 已取消预约，释放 1 个名额"
      pick(full[0]?.i ?? choice)
    } else {
      next[choice] = await reserve(fixture,choice)
      msg = label(choice)+" 已补位"
    }
    const ledger = await api("demo/ledger",fixture.token)
    update(ledger)
    setRows(next)
    note(msg)
  }
  const active = rows.length > 0
  const ready = !busy && !error
  return <ConfigProvider theme={{token:{colorPrimary:"#106857",borderRadius:8,
      fontFamily:"'Segoe UI','Microsoft YaHei',sans-serif", controlHeight:36}}}>
    <header><div className="shell bar">
      <div className="brand"><b><ApartmentOutlined/></b>Quota Desk</div>
      <span className="mode">面试工作台</span><div className="grow"/>
      <span className="mock">模拟账号</span>
      <Select aria-label="切换模拟账号" value={who} onChange={operator}
        options={profiles.map(value=>({value,label:value}))}/>
    </div></header>
    <div className="shell">
      <div className="top">
        <div><div className="small">站点排期　 /　 合成数据演示</div>
          <h1>北港站 <span>面试名额</span></h1>
          <div className="meta"><CalendarOutlined/> 2030 年 1 月 2 日　09:00　·　北京时间</div>
        </div>
        <Button type="primary" size="large" loading={busy} onClick={()=>run(start)}
          icon={active ? <ReloadOutlined/> : <ArrowRightOutlined/>}>{active ? "新开一轮" : "提交 50 人预约"}</Button>
      </div>
      {error && <Alert type="error" message={error}/>}
      <Watermark content={[who,today()]} width={126} height={39} rotate={-19}
        gap={[97,66]} font={{fontSize:12,color:"rgba(27,61,56,.125)"}}>
        <div className="deck">
          <main>
            <div className="statline">
              <div><small>参与预约</small><strong>{rows.length}</strong></div>
              <div><small>预约成功</small><strong className="positive">{total}</strong></div>
              <div><small>满额未约</small><strong>{full.length}</strong></div>
              <div><small>剩余名额</small><strong>{summary.open_quota}<em> / 5</em></strong></div>
            </div>
            <h2>候选人 <span>{active ? "选中编号后可取消预约或补位" : "开始后显示 50 位候选人的预约结果"}</span></h2>
            <div className="matrix">{Array.from({length:50},(_,i)=>{
              const status = rows[i]?.status || "idle"
              return <button key={i} type="button" className={status+(choice===i?" picked":"")}
                disabled={!ready || !active} onClick={()=>pick(i)} aria-pressed={choice===i}
                aria-label={label(i)+" "+({booked:"已预约",cancelled:"已取消",full:"满额未约",idle:"未开始"})[status]}>{label(i)}</button>
            })}</div>
            <div className="legend"><i/> 已预约 <i/> 满额未约 <i/> 已取消</div>
          </main>
          <aside>
            <h2>当前操作</h2>
            {row ? <div className="action">
              <div><b>{label(choice)}</b>　{row.status === "booked" ? "已预约" : row.status === "cancelled" ? "已取消" : "满额未约"}</div>
              <Button block disabled={!ready || (row.status !== "booked" && !summary.open_quota)}
                onClick={()=>run(change)}>{row.status === "booked" ? "取消预约并释放名额" : summary.open_quota ? "确认补位" : "暂无空位"}</Button>
            </div> : <p>点击上方按钮提交首批预约。取消一个已预约名额后，可选另一位候选人补位。</p>}
            <h2>事件核对</h2>
            <div className="ledger"><span>创建事件</span><b>{summary.created_events}</b>
              <span>取消事件</span><b>{summary.cancelled_events}</b>
              <span>有效预约</span><b>{summary.booked}</b></div>
            {active && !error && total===summary.booked && total + summary.open_quota===5 &&
              summary.created_events - summary.cancelled_events===total &&
              <div className="ok"><CheckOutlined/> 名额与事件一致</div>}
            <ol aria-live="polite">{events.map((e,i)=><li key={i}>{e}</li>)}</ol>
          </aside>
        </div>
      </Watermark>
      <footer>个人水印　{who} · {today()} <span>仅使用合成记录</span></footer>
    </div>
  </ConfigProvider>
}
createRoot(document.getElementById("root")).render(<Desk/>)
