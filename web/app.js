const { createApp } = Vue;

createApp({
  data() {
    return {
      view: "search",
      error: null,
      loading: false,

      // 搜索
      q: "",
      user: "",
      dateFrom: "",
      dateTo: "",
      sort: "time_desc",
      page: 1,
      pageSize: 20,
      results: [],
      total: 0,
      coverageNote: "",

      // 视频
      videos: [],
      importLinks: "",
      videoStatusFilter: "",
      discoveryKeywords: "",
      discoveryAuthors: "",
      discoveryTopN: 20,

      // 发现与手动导入
      importFormat: "json",
      importData: "",
      importVideoUrl: "",

      // 任务
      tasks: [],
      taskStatusFilter: "",
      _pollTimer: null,

      // 数据
      stats: null,

      // 弹窗
      modal: null, // 'user' | 'video' | 'similar'
      userProfile: null,
      videoAnalysis: null,
      similarResult: null,
    };
  },

  computed: {
    hasMore() {
      return this.page * this.pageSize < this.total;
    },
    activeTasks() {
      return this.tasks.filter(t => t.status === "running" || t.status === "queued");
    },
    runningTask() {
      return this.tasks.find(t => t.status === "running") || null;
    },
  },

  methods: {
    async run(fn) {
      this.loading = true;
      this.error = null;
      try {
        await fn();
      } catch (e) {
        this.error = e.message || String(e);
      } finally {
        this.loading = false;
      }
    },

    async setView(v) {
      this.view = v;
      if (v === "videos") await this.loadVideos();
      if (v === "tasks") await this.loadTasks();
      if (v === "data") await this.loadStats();
      this._restartPoll();
    },

    _restartPoll() {
      if (this._pollTimer) clearInterval(this._pollTimer);
      this._pollTimer = setInterval(async () => {
        if (this.activeTasks.length > 0 || this.view === "tasks") {
          const r = await api.get("/tasks" + qs({ status: this.taskStatusFilter }));
          this.tasks = r.items;
          if (this.activeTasks.length === 0) {
            clearInterval(this._pollTimer);
            this._pollTimer = null;
            if (this.view === "videos") await this.loadVideos();
          }
        }
      }, 2000);
    },

    // ---- 搜索 ----
    async search() {
      await this.run(async () => {
        this.page = 1;
        const params = {
          q: this.q, user: this.user, date_from: this.dateFrom,
          date_to: this.dateTo, sort: this.sort, page: this.page, page_size: this.pageSize,
        };
        const r = await api.get("/comments" + qs(params));
        this.results = r.items;
        this.total = r.total;
        this.coverageNote = r.coverage_note;
      });
    },

    async goPage(p) {
      this.page = p;
      await this.run(async () => {
        const params = {
          q: this.q, user: this.user, date_from: this.dateFrom,
          date_to: this.dateTo, sort: this.sort, page: this.page, page_size: this.pageSize,
        };
        const r = await api.get("/comments" + qs(params));
        this.results = r.items;
        this.total = r.total;
      });
    },

    escapeHtml(s) {
      return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
      }[c]));
    },
    escapeRegExp(s) {
      return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    },
    highlight(text) {
      let t = this.escapeHtml(text);
      const kw = (this.q || "").trim();
      if (!kw) return t;
      const re = new RegExp(this.escapeRegExp(kw), "gi");
      return t.replace(re, (m) => "<mark>" + m + "</mark>");
    },
    fmtTime(s) {
      if (!s) return "";
      return s.replace("T", " ").slice(0, 19);
    },

    // ---- 视频 ----
    async loadVideos() {
      await this.run(async () => {
        const r = await api.get("/videos" + qs({ status: this.videoStatusFilter }));
        this.videos = r.items;
      });
    },
    async importVideos() {
      const links = this.importLinks.split("\n").map((s) => s.trim()).filter(Boolean);
      if (!links.length) return;
      await this.run(async () => {
        const r = await api.post("/videos/import", { links });
        this.error = null;
        alert(`已导入：新增 ${r.created} 个，跳过 ${r.skipped} 个，已加入采集队列`);
        this.importLinks = "";
        await this.loadVideos();
        await this.loadTasks();
        this._restartPoll();
      });
    },
    async collect(video) {
      await this.run(async () => {
        await api.post(`/videos/${video.id}/collect`);
        await this.loadVideos();
      });
    },
    async deleteVideo(v) {
      if (!confirm(`确定删除「${v.title || v.platform_video_id}」？此操作不可撤销。`)) return;
      await this.run(async () => {
        await api.del(`/videos/${v.id}`);
        await this.loadVideos();
      });
    },
    async cleanupZeroComment() {
      if (!confirm("将删除所有已采集完成但评论数为 0 的视频，确定继续？")) return;
      await this.run(async () => {
        const r = await api.del("/videos/cleanup");
        alert(`已清理 ${r.deleted} 个无评论视频`);
        await this.loadVideos();
      });
    },
    async runDiscovery() {
      const keywords = this.discoveryKeywords.split(",").map((s) => s.trim()).filter(Boolean);
      const authors = this.discoveryAuthors.split("\n").map((s) => s.trim()).filter(Boolean);
      const sources = [];
      if (keywords.length) sources.push("keyword");
      if (authors.length) sources.push("author");
      if (!sources.length) {
        alert("请输入关键词或作者主页链接");
        return;
      }
      await this.run(async () => {
        const r = await api.post("/discovery/run", { sources, keywords, authors, top_n: this.discoveryTopN });
        if (r.error) { alert(r.error); return; }
        alert(`批量导入完成：新增 ${r.discovered} 个视频，入队 ${r.queued} 个采集任务`);
        await this.loadVideos();
        await this.loadTasks();
      });
    },
    async runHotImport() {
      await this.run(async () => {
        const r = await api.post("/discovery/run", { sources: ["hot"], keywords: [], authors: [], top_n: this.discoveryTopN });
        if (r.error) { alert(r.error); return; }
        alert(`爆火视频导入完成：新增 ${r.discovered} 个视频，入队 ${r.queued} 个采集任务`);
        await this.loadVideos();
        await this.loadTasks();
      });
    },
    async importComments() {
      const data = this.importData.trim();
      if (!data) return;
      await this.run(async () => {
        const r = await api.post("/imports/comments", {
          format: this.importFormat,
          data: this.importData,
          video_url: this.importVideoUrl || null,
        });
        const errNote = r.errors && r.errors.length ? `，${r.errors.length} 条错误` : "";
        alert(`导入完成：新增 ${r.created} 条评论${errNote}`);
        this.importData = "";
        this.importVideoUrl = "";
        await this.loadVideos();
        await this.loadStats();
      });
    },
    statusTag(s) {
      const map = {
        pending: "yellow", collecting: "blue", done: "green",
        partial: "yellow", failed: "red", paused: "yellow",
      };
      return map[s] || "yellow";
    },
    statusText(s) {
      const map = {
        pending: "待采集", collecting: "采集中", done: "已完成",
        partial: "部分完成", failed: "失败", paused: "已暂停", queued: "排队中", running: "运行中",
      };
      return map[s] || s;
    },

    // ---- 任务 ----
    async loadTasks() {
      await this.run(async () => {
        const r = await api.get("/tasks" + qs({ status: this.taskStatusFilter }));
        this.tasks = r.items;
        if (this.activeTasks.length > 0) this._restartPoll();
      });
    },
    async pauseTask(t) { await api.post(`/tasks/${t.id}/pause`); await this.loadTasks(); },
    async resumeTask(t) { await api.post(`/tasks/${t.id}/resume`); await this.loadTasks(); },
    async deleteTask(t) {
      if (!confirm("确认删除该任务？")) return;
      await api.del(`/tasks/${t.id}`);
      await this.loadTasks();
    },

    // ---- 数据 ----
    async loadStats() {
      await this.run(async () => {
        this.stats = await api.get("/stats");
      });
    },
    exportUrl(format) {
      return "/api/export/comments" + qs({
        format, q: this.q, user: this.user, date_from: this.dateFrom, date_to: this.dateTo,
      });
    },
    async deleteAll() {
      if (!confirm("将彻底删除本地全部数据（视频、评论、用户、任务、快照），确定？")) return;
      await this.run(async () => {
        await api.del("/data");
        await this.loadStats();
        await this.loadVideos();
        await this.loadTasks();
      });
    },

    // ---- 用户画像 ----
    async openUser(user) {
      await this.run(async () => {
        this.userProfile = await api.get(`/users/${user.id}`);
        this.modal = "user";
      });
    },

    // ---- 视频分析 ----
    async openVideo(video) {
      await this.run(async () => {
        this.videoAnalysis = await api.get(`/videos/${video.id}/analysis`);
        this.modal = "video";
      });
    },

    // ---- 相似评论 ----
    async showSimilar(c) {
      await this.run(async () => {
        this.similarResult = await api.get(`/comments/${c.id}/similar`);
        this.modal = "similar";
      });
    },

    closeModal() { this.modal = null; },
    sentiText(s) {
      return { positive: "正面", negative: "负面", neutral: "中立" }[s] || s;
    },
  },

  template: `
  <div>
    <nav>
      <button :class="{active: view==='search'}" @click="setView('search')">评论搜索</button>
      <button :class="{active: view==='videos'}" @click="setView('videos')">视频管理</button>
      <button :class="{active: view==='tasks'}" @click="setView('tasks')">采集任务</button>
      <button :class="{active: view==='data'}" @click="setView('data')">数据与导出</button>
    </nav>

    <!-- 全局采集状态条 -->
    <div v-if="activeTasks.length > 0" class="crawl-bar">
      <span v-if="runningTask">
        <span class="crawl-dot"></span>
        正在采集：<b>{{ runningTask.video_title }}</b>
        &nbsp;已采集 <b>{{ runningTask.live_count }}</b> 条
        <span v-if="runningTask.live_count > 0" class="crawl-progress-wrap">
          <span class="crawl-progress-fill" :style="{width: Math.min(runningTask.live_count / 500 * 100, 100) + '%'}"></span>
        </span>
      </span>
      <span v-else>
        <span class="crawl-dot queued"></span>
        排队中 {{ activeTasks.length }} 个任务…
      </span>
    </div>

    <div v-if="error" class="error">{{ error }}</div>

    <!-- 搜索 -->
    <div v-if="view==='search'" class="card">
      <h1>评论搜索</h1>
      <div class="row">
        <input class="grow" v-model="q" placeholder="关键词，如：价格 / 性价比" @keyup.enter="search">
        <input v-model="user" placeholder="用户昵称或ID">
        <input type="date" v-model="dateFrom">
        <input type="date" v-model="dateTo">
        <select v-model="sort">
          <option value="time_desc">按时间倒序</option>
          <option value="likes_desc">按点赞倒序</option>
        </select>
        <button class="btn" @click="search" :disabled="loading">搜索</button>
      </div>
      <p class="muted" v-if="coverageNote">{{ coverageNote }}</p>

      <table v-if="results.length">
        <thead><tr><th>评论</th><th>用户</th><th>视频</th><th>时间</th><th>点赞</th><th></th></tr></thead>
        <tbody>
          <tr v-for="c in results" :key="c.id">
            <td style="max-width:420px" v-html="highlight(c.content)"></td>
            <td><span v-if="c.user" class="link" @click="openUser(c.user)">{{ c.user.nickname }}</span><span v-else class="muted">未知用户</span></td>
            <td><span class="link" @click="openVideo(c.video)">{{ c.video.title }}</span></td>
            <td class="small">{{ fmtTime(c.publish_time) }}</td>
            <td>{{ c.like_count }}</td>
            <td><button class="btn ghost small" @click="showSimilar(c)">相似</button></td>
          </tr>
        </tbody>
      </table>
      <p v-else-if="!loading" class="muted">暂无结果，先到「视频管理」导入并采集一些视频。</p>

      <div class="pager" v-if="total > 0">
        <button class="btn ghost small" @click="goPage(page-1)" :disabled="page<=1">上一页</button>
        <span class="muted">第 {{ page }} 页 / 共 {{ total }} 条</span>
        <button class="btn ghost small" @click="goPage(page+1)" :disabled="!hasMore">下一页</button>
      </div>
    </div>

    <!-- 视频管理 -->
    <div v-if="view==='videos'">
      <div class="card">
        <h1>导入视频链接</h1>
        <textarea v-model="importLinks" placeholder="每行一个视频链接或视频ID，例如：&#10;https://www.douyin.com/video/1234567890&#10;1234567890"></textarea>
        <div class="row" style="margin-top:10px">
          <button class="btn" @click="importVideos" :disabled="loading">导入并采集</button>
        </div>
      </div>

      <div class="card">
        <div class="row">
          <h2 class="grow">已收录视频</h2>
          <select v-model="videoStatusFilter" @change="loadVideos">
            <option value="">全部状态</option>
            <option value="pending">待采集</option>
            <option value="done">已完成</option>
            <option value="failed">失败</option>
          </select>
        </div>
        <table v-if="videos.length">
          <thead><tr><th>标题</th><th>分类</th><th>评论数</th><th>状态</th><th></th></tr></thead>
          <tbody>
            <tr v-for="v in videos" :key="v.id">
              <td style="max-width:420px">{{ v.title }}</td>
              <td>{{ v.category }}</td>
              <td>{{ v.comment_count }}</td>
              <td><span class="tag" :class="statusTag(v.crawl_status)">{{ statusText(v.crawl_status) }}</span></td>
              <td>
                <button class="btn ghost small" @click="collect(v)">采集</button>
                <button class="btn ghost small" @click="openVideo(v)">分析</button>
                <button class="btn ghost small" style="color:#c0392b" @click="deleteVideo(v)">删除</button>
              </td>
            </tr>
          </tbody>
        </table>
        <p v-else class="muted">还没有视频，先在上方导入。</p>
      </div>

      <div class="card">
        <h1>一键批量导入</h1>
        <p class="muted">按关键词搜索或作者主页批量拉取视频；也可一键导入点赞最高的爆火视频（每次起一次浏览器，几十秒）。</p>
        <div class="row" style="margin-top:10px">
          <input class="grow" v-model="discoveryKeywords" placeholder="关键词，逗号分隔，如：经济,楼市" @keyup.enter="runDiscovery">
          <input v-model.number="discoveryTopN" type="number" min="1" max="100" style="width:90px" title="每个来源最多导入条数">
        </div>
        <div class="row" style="margin-top:10px">
          <textarea v-model="discoveryAuthors" placeholder="作者主页链接或 sec_uid，每行一个" style="min-height:60px"></textarea>
        </div>
        <div class="row" style="margin-top:10px">
          <button class="btn" @click="runDiscovery" :disabled="loading">一键批量导入</button>
          <button class="btn" @click="runHotImport" :disabled="loading">一键导入爆火视频</button>
          <button class="btn" @click="cleanupZeroComment" :disabled="loading">清理无评论视频</button>
        </div>
      </div>

      <div class="card">
        <h1>手动导入评论</h1>
        <p class="muted">粘贴 JSON（评论对象数组）或 CSV（带表头），作为最稳定的真实数据源。</p>
        <div class="row" style="margin-top:10px">
          <select v-model="importFormat">
            <option value="json">JSON</option>
            <option value="csv">CSV</option>
          </select>
          <input class="grow" v-model="importVideoUrl" placeholder="默认视频链接（行内缺视频信息时用，可选）">
        </div>
        <textarea v-model="importData" style="margin-top:10px" placeholder='JSON 例：&#10;[{"content":"这条评论讲得很实在","platform_video_id":"1234567890","video_title":"示例"}]&#10;&#10;CSV 例（表头）：&#10;platform_video_id,video_title,content,nickname,platform_uid,like_count'></textarea>
        <div class="row" style="margin-top:10px">
          <button class="btn" @click="importComments" :disabled="loading">导入评论</button>
        </div>
      </div>
    </div>

    <!-- 任务 -->
    <div v-if="view==='tasks'" class="card">
      <div class="row">
        <h2 class="grow">采集任务</h2>
        <select v-model="taskStatusFilter" @change="loadTasks">
          <option value="">全部</option>
          <option value="queued">排队中</option>
          <option value="running">运行中</option>
          <option value="done">已完成</option>
          <option value="failed">失败</option>
        </select>
      </div>
      <table v-if="tasks.length">
        <thead><tr><th>ID</th><th>视频</th><th>状态</th><th>进度</th><th>重试</th><th>错误</th><th></th></tr></thead>
        <tbody>
          <tr v-for="t in tasks" :key="t.id">
            <td>{{ t.id }}</td>
            <td class="small" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="t.video_title">{{ t.video_title }}</td>
            <td><span class="tag" :class="statusTag(t.status)">{{ statusText(t.status) }}</span></td>
            <td style="min-width:120px">
              <template v-if="t.status==='running'">
                <div class="crawl-progress-wrap inline">
                  <span class="crawl-progress-fill" :style="{width: Math.min((t.live_count||0)/500*100,100)+'%'}"></span>
                </div>
                <span class="small muted"> {{ t.live_count }}/500</span>
              </template>
              <template v-else-if="t.status==='done'">
                <span class="small muted">{{ (t.cursor&&t.cursor.primary_count) || '—' }} 条</span>
              </template>
              <span v-else class="small muted">—</span>
            </td>
            <td>{{ t.retry_count }}</td>
            <td class="small muted">{{ t.error_message }}</td>
            <td>
              <button v-if="t.status==='queued'" class="btn ghost small" @click="pauseTask(t)">暂停</button>
              <button v-if="t.status==='paused' || t.status==='failed'" class="btn ghost small" @click="resumeTask(t)">重试</button>
              <button class="btn ghost small" @click="deleteTask(t)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="muted">暂无任务。</p>
    </div>

    <!-- 数据与导出 -->
    <div v-if="view==='data'">
      <div class="card">
        <h1>数据与导出</h1>
        <div class="chips" v-if="stats">
          <span class="chip">视频 {{ stats.videos }}</span>
          <span class="chip">评论 {{ stats.comments }}</span>
          <span class="chip">用户 {{ stats.users }}</span>
          <span class="chip">最后同步 {{ fmtTime(stats.last_synced_at) || '—' }}</span>
        </div>
        <div class="row">
          <a class="btn" :href="exportUrl('json')">导出 JSON</a>
          <a class="btn" :href="exportUrl('csv')">导出 CSV</a>
          <button class="btn danger" @click="deleteAll">彻底删除本地数据</button>
        </div>
        <p class="muted" style="margin-top:10px">导出范围跟随上方「评论搜索」的筛选条件（关键词/用户/时间）。</p>
      </div>
    </div>

    <!-- 用户画像弹窗 -->
    <div v-if="modal==='user' && userProfile" class="modal-mask" @click.self="closeModal">
      <div class="modal">
        <div class="modal-header">
          <h2>{{ userProfile.user.nickname }}</h2>
          <button class="btn ghost small" @click="closeModal">关闭</button>
        </div>
        <p class="muted">{{ userProfile.coverage_note }}</p>
        <div class="chips">
          <span class="chip">评论 {{ userProfile.features.sample_count }} 条</span>
          <span class="chip">平均长度 {{ userProfile.features.avg_length }}</span>
          <span v-for="(n,k) in userProfile.features.sentiment_dist" :key="k" class="chip">{{ sentiText(k) }} {{ n }}</span>
        </div>
        <h2>派别倾向</h2>
        <div class="chips">
          <span class="chip">判定：{{ userProfile.features.faction || '无倾向' }}</span>
          <span v-for="(n,k) in userProfile.features.faction_dist" :key="k" class="chip">{{ k }} {{ n }}</span>
          <span v-if="!userProfile.features.faction_dist || !Object.keys(userProfile.features.faction_dist).length" class="muted">暂无</span>
        </div>
        <h2>高频关键词</h2>
        <div class="chips">
          <span v-for="kw in userProfile.features.top_keywords" :key="kw.word" class="chip">{{ kw.word }} ×{{ kw.count }}</span>
          <span v-if="!userProfile.features.top_keywords.length" class="muted">暂无</span>
        </div>
        <h2>活跃时段</h2>
        <div class="chips">
          <span v-for="h in userProfile.features.active_hours" :key="h.hour" class="chip">{{ h.hour }}时 ×{{ h.count }}</span>
          <span v-if="!userProfile.features.active_hours.length" class="muted">暂无</span>
        </div>
        <h2>出现过的视频（{{ userProfile.appeared_videos.length }}）</h2>
        <ul>
          <li v-for="v in userProfile.appeared_videos" :key="v.id" class="small">{{ v.title }}</li>
        </ul>
        <h2>评论时间线</h2>
        <div v-for="c in userProfile.timeline" :key="c.id" class="sim-item">
          <div v-html="highlight(c.content)"></div>
          <div class="muted small">{{ c.video ? c.video.title : "未知视频" }} · {{ fmtTime(c.publish_time) }}</div>
        </div>
      </div>
    </div>

    <!-- 视频分析弹窗 -->
    <div v-if="modal==='video' && videoAnalysis" class="modal-mask" @click.self="closeModal">
      <div class="modal">
        <div class="modal-header">
          <h2>{{ videoAnalysis.video.title }}</h2>
          <button class="btn ghost small" @click="closeModal">关闭</button>
        </div>
        <div class="chips">
          <span class="chip">评论 {{ videoAnalysis.comment_total }} 条</span>
          <span v-for="(n,k) in videoAnalysis.sentiment_dist" :key="k" class="chip">{{ sentiText(k) }} {{ n }}</span>
        </div>
        <h2>派别分布</h2>
        <div class="chips">
          <span v-for="(n,k) in videoAnalysis.faction_dist" :key="k" class="chip">{{ k }} {{ n }}</span>
          <span v-if="!videoAnalysis.faction_dist || !Object.keys(videoAnalysis.faction_dist).length" class="muted">暂无</span>
        </div>
        <h2>IP 属地分布</h2>
        <div class="chips">
          <span v-for="(n,k) in videoAnalysis.ip_dist" :key="k" class="chip">{{ k }} {{ n }}</span>
          <span v-if="!videoAnalysis.ip_dist || !Object.keys(videoAnalysis.ip_dist).length" class="muted">暂无（需重新采集才能获取属地数据）</span>
        </div>
        <h2>高频关键词</h2>
        <div class="chips">
          <span v-for="kw in videoAnalysis.top_keywords" :key="kw.word" class="chip">{{ kw.word }} ×{{ kw.count }}</span>
        </div>
        <h2>活跃用户</h2>
        <ul>
          <li v-for="u in videoAnalysis.active_users" :key="u.user_id" class="small">{{ u.nickname }} · {{ u.count }} 条</li>
        </ul>
        <h2>评论主题聚类</h2>
        <div v-for="cl in videoAnalysis.clusters" :key="cl.label" class="sim-item">
          <div class="small muted">主题 {{ cl.label + 1 }}（{{ cl.size }} 条）·
            <span v-for="kw in cl.keywords" :key="kw.word">{{ kw.word }} </span>
          </div>
          <div v-for="s in cl.sample" :key="s.id" class="small">{{ s.content }}</div>
        </div>
      </div>
    </div>

    <!-- 相似评论弹窗 -->
    <div v-if="modal==='similar' && similarResult" class="modal-mask" @click.self="closeModal">
      <div class="modal">
        <div class="modal-header">
          <h2>相似评论</h2>
          <button class="btn ghost small" @click="closeModal">关闭</button>
        </div>
        <div class="sim-item">
          <div v-html="highlight(similarResult.target.content)"></div>
          <div class="muted small">目标评论</div>
        </div>
        <div v-for="s in similarResult.similar" :key="s.comment.id" class="sim-item">
          <div v-html="highlight(s.comment.content)"></div>
          <div class="muted small">
            相似度 {{ (s.similarity * 100).toFixed(1) }}% ·
            <span v-if="s.comment.user" class="link" @click="openUser(s.comment.user)">{{ s.comment.user.nickname }}</span><span v-else class="muted">未知用户</span>
          </div>
        </div>
        <p v-if="!similarResult.similar.length" class="muted">暂无相似评论。</p>
      </div>
    </div>
  </div>
  `,
}).mount("#app");
