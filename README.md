# QWeather Service for Home Assistant

和风天气统一后端，自定义集成 Domain: qweather_service。当前 v0.1.3；v0.1.1 已通过双地点实机综合验收。v0.1.2 升级验收待进行。

- 仅使用和风天气，不包含其他天气数据源。
- JWT (Ed25519) 后端自动签名。私钥保存在 HA 本地配置条目，务必保护 HA 备份；不会从 WebSocket 或诊断返回。
- 当前、每日、逐小时天气，空气质量，官方预警；按需分钟降水、历史天气、生活指数和日出日落。
- 同地点同接口共享有界内存缓存；过期不返回，GeoAPI 不缓存到磁盘。
- HA 家庭位置默认启用；选项支持其他固定坐标和 person/device_tracker/zone 动态位置。
- 以 45,000 次本地每月尝试请求为保护上限，40,000 次后拒绝可选接口请求。失败尝试也计数；写入失败不发送。
- 财务汇总权限必须开启：当月费用大于零或财务快照过期，停止新业务请求。账户统计为最近 24 小时，不能作为月度总请求量；其他应用、安装前用量、计费延迟及账期差异仍可能产生费用，不承诺绝对零费用。应在官方控制台监控账户并将本凭据仅用于一个 HA。
- 保留每项数据的时间、单位及来源；分钟降水过期不展示，历史数据仅接受匹配 LocationID 且每日极值与小时数据基本一致的结果。预报准确度需要实际对照验证。
- 仅供合法使用和风天气 API；服务数据许可与本仓库 MIT 代码许可证不同。使用者须遵守 https://developer.qweather.com/attribution.html 和官方服务条款。

## v0.1.3

- 更换独立 Q 字母天气图标，沿用用户确认的蓝色渐变、云朵与太阳设计；提供 256/512 px 透明背景 PNG，原始设计不变。仅品牌资源及版本更新，不修改天气数据逻辑。

## v0.1.2

- 原创天气图标，HA 2026.3+ 本地品牌资源；方形标识同时作为 Logo 回退。非和风天气官方商标。
- 中文实体名称、整数显示精度、额度实时更新；保留原有唯一标识及配置。
- 地点搜索增加 display_label、administration；原 label 不变。
- 分钟降水诊断包含更新时间、数据年龄、未来点数及摘要隐藏原因；预警传感器增加结构化详情。
- status 返回真实集成版本，诊断不包含凭据和位置坐标。

## Installation

HACS 自定义仓库添加 https://github.com/Boxzhi/ha-qweather ，分类 Integration。正式 Release 发布后安装，重启 HA，再在集成页面添加 QWeather。最低目标 HA 2026.12.0。

配置 API Host、Developer ID、Project ID、Credential ID、Ed25519 私钥 PEM。控制台只开启需要的 8 类免费额度服务，并开启财务汇总与请求量汇总权限。不要把凭据放进代码仓库。

## Interfaces

Python: custom_components.qweather_service.async_weather(hass, latitude, longitude, parts=..., location_id=None, date=None), async_search(hass, query).

WebSocket:
- qweather_service/weather: latitude, longitude, parts (optional list), location_id, date (YYYY-MM-DD).
- qweather_service/search: query (admin only).
- qweather_service/reverse: latitude, longitude.
- qweather_service/status: admin only; local quota, finance and rolling stats.

Actions (response only): qweather_service.get_weather, qweather_service.search.

Supported parts: current, daily, hourly, air, alerts, minutely, history, indices, sun. Default current/daily/hourly/air/alerts. Historical requests require explicit date and verified LocationID matching coordinates; sun requires local date. Daily response has separate daytime/nighttime precipitation probabilities, not a fabricated calendar-day probability. All coordinates for gridded weather are rounded to 2 decimals. Results contain source, latitude, longitude, attribution, units, data, errors. Consumers must check errors and never render missing data as zero. No credential material is exposed.

Native weather entities include daily/hourly forecasts; additional AQI, PM2.5, warning count and local monthly request sensors. Options accept up to ten additional locations, each with stable id and name, mode fixed with latitude/longitude or entity with entity_id.

## Validation

GitHub Actions runs offline unit tests, HA interface imports/schema validation, Hassfest and HACS. No real credentials or external QWeather calls in CI. Real HA setup, runtime and forecast accuracy remain to be tested before consumers migrate.
