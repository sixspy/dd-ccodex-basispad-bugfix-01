window.FillsView = {
  props: ["rows", "recon"],
  computed: {
    edgeByPair() {
      const m = {};
      (this.recon || []).forEach((r) => { m[r.sleeve_id + ":" + r.instrument_id] = r; });
      return m;
    }
  },
  methods: {
    edgeOf(r) { return this.edgeByPair[r.sleeve_id + ":" + r.instrument_id]; },
    edgeTag(s) { return s === "synced" ? "ok" : (s === "missing_position_edge" ? "bad" : "warn"); },
    edgeLabel(s) {
      return { synced: "齐套", missing_position_edge: "缺仓位边", orphan_position: "仓边超出" }[s] || s;
    }
  },
  template: `
  <div>
    <div class="panel">
      <h3>成交回报</h3>
      <table>
        <thead><tr><th>编码</th><th>委托</th><th>簿</th><th>标的</th><th>方向</th><th>价格</th><th>数量</th><th>手续费</th><th>来源</th><th>仓位边</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id">
            <td>{{ r.code }}</td><td>{{ r.ticket_id }}</td><td>{{ r.sleeve_id }}</td><td>{{ r.instrument_id }}</td>
            <td>{{ r.side }}</td><td>{{ r.price }}</td><td>{{ r.qty }}</td><td>{{ r.fee }}</td><td>{{ r.source }}</td>
            <td><span v-if="edgeOf(r)" class="tag" :class="edgeTag(edgeOf(r).status)">{{ edgeLabel(edgeOf(r).status) }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h3>仓位对账（成交 ↔ 仓位边，交班对照）</h3>
      <table>
        <thead><tr><th>簿</th><th>标的</th><th>成交合计</th><th>正式仓位</th><th>仓位差额</th><th>状态</th><th>成交号</th></tr></thead>
        <tbody>
          <tr v-for="r in recon" :key="r.sleeve_id + '-' + r.instrument_id">
            <td>{{ r.sleeve_id }}</td><td>{{ r.instrument_id }}</td>
            <td>{{ r.fill_qty_sum }}</td><td>{{ r.position_qty }}</td><td>{{ r.divergence }}</td>
            <td><span class="tag" :class="edgeTag(r.status)">{{ edgeLabel(r.status) }}</span></td>
            <td>{{ (r.fill_codes || []).join(", ") }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`
};
