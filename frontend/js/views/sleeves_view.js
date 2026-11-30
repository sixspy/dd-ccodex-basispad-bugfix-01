window.SleevesView = {
  props: ["rows"],
  emits: ["refresh"],
  data() {
    return { detail: null, err: "" };
  },
  methods: {
    async open(id) {
      this.err = "";
      try { this.detail = await BasisAPI.sleeve(id); }
      catch (e) { this.err = e.message; }
    },
    close() { this.detail = null; },
    edgeTag(s) { return s === "synced" ? "ok" : (s === "missing_position_edge" ? "bad" : "warn"); },
    edgeLabel(s) {
      return { synced: "齐套", missing_position_edge: "缺仓位边", orphan_position: "仓边超出" }[s] || s;
    }
  },
  template: `
  <div>
    <div class="panel">
      <h3>策略纸面簿</h3>
      <table>
        <thead><tr><th>编码</th><th>名称</th><th>负责人</th><th>权益</th><th>敞口上限</th><th>状态</th><th>仓位边</th><th></th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id">
            <td>{{ r.code }}</td><td>{{ r.title }}</td><td>{{ r.owner }}</td>
            <td>{{ r.base_equity }}</td><td>{{ r.max_gross_exposure }}</td>
            <td><span class="tag" :class="r.status==='active'?'ok':(r.status==='frozen'?'warn':'')">{{ r.status }}</span></td>
            <td><span class="tag" :class="edgeTag(r.pos_edge_status)">{{ edgeLabel(r.pos_edge_status) }}</span></td>
            <td><button class="btn secondary" @click="open(r.id)">仓位</button></td>
          </tr>
        </tbody>
      </table>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel" v-if="detail">
      <h3>{{ detail.code }} 仓位明细
        <button class="btn secondary" @click="close">收起</button>
      </h3>
      <table>
        <thead><tr><th>标的</th><th>数量</th><th>均价</th><th>已实现盈亏</th><th>仓位边</th></tr></thead>
        <tbody>
          <tr v-for="p in detail.positions" :key="p.id">
            <td>{{ p.instrument_id }}</td><td>{{ p.qty }}</td><td>{{ p.avg_entry }}</td><td>{{ p.realized_pnl }}</td>
            <td><span class="tag" :class="edgeTag((detail.pos_edge || []).find(e => e.instrument_id === p.instrument_id)?.status || 'synced')">
              {{ edgeLabel((detail.pos_edge || []).find(e => e.instrument_id === p.instrument_id)?.status || 'synced') }}</span></td>
          </tr>
        </tbody>
      </table>
      <div v-if="!detail.positions.length" class="meta">暂无仓位</div>
      <p class="meta" v-if="detail.margin">
        保证金：权益 {{ detail.margin.equity }} · 占用 {{ detail.margin.used_margin }} · 可用 {{ detail.margin.available }} · {{ detail.margin.status }}
      </p>
    </div>
  </div>`
};
