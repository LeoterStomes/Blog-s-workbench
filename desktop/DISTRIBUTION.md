# Ray Workbench 发行版配置

发行版不包含 Python 后端、`.env`、数据库凭据或 FFmpeg。桌面端只负责界面和内嵌浏览器，所有 API 请求转发到部署好的后端。

构建前把 `app-config.json` 改为：

```json
{
  "backendUrl": "https://workbench-api.example.com"
}
```

也可以只在构建环境中设置 `WORKBENCH_BACKEND_URL`。后端服务器必须对桌面端可访问，并提供 `/api/health`。

源码运行不受影响：开发模式仍会启动本地 `python-backend`。
