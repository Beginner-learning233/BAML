# BAML · Blue Archive Mod Launcher

**v1.5.0 · Windows x64 · 简体中文 / English**

[English guide](README_EN.md) · [中文使用说明](00-使用说明.txt) · [完整文档](BAML/README.md)

BAML 用于管理本地 Mod、保存多套预设、检查资源冲突和启动日服客户端。当前自动部署仅支持日服 1.75.0 

> **使用前请注意**  
> 按预设启动会临时修改共享游戏目录，其他启动入口也可能看到修改。仅在允许修改资源的环境使用，联机使用可能影响账号。请勿在会话期间更新游戏或同时运行其他启动器。退出游戏后，等 BAML 确认还原完成再关闭程序。

## 使用

1. 在客户端设置中分别选择游戏安装目录和对应的官方启动器，保存设置。
2. 在 Mod 仓库中选择预设，勾选要启用的角色，核对启用数量。
3. 完全退出游戏和官方启动器，包括托盘。点击右下角“按预设启动 Mod”，在确认框里检查角色名单。
4. 在官方启动器内开始游戏，保持 BAML 运行。游戏结束后 BAML 会尝试恢复两位角色的原版资源。
5. 异常退出后，关闭游戏和启动器，用原数据目录打开 BAML 并选择“恢复未完成的会话”。

本仓库不提供游戏文件、角色 Mod、转换缓存、用户配置、截图或日志。导入和管理功能可以单独使用。自动部署需自行提供匹配的原始 Mod 和 BAML-Data/AutoAssets/JP-1.75.0 下的适配文件。“PC 适配”只会导出到 PCExports。

## 从源码运行

在 Windows 上安装 CPython 3.13.5 x64，在仓库根目录打开 PowerShell。

~~~powershell
py -3.13 -m venv BAML\.venv
BAML\.venv\Scripts\python.exe -m pip install -r BAML\requirements-build.txt
BAML\.venv\Scripts\python.exe -m pip install --target vendor -r requirements-pc.txt
.\BAML\run.cmd
~~~

## 测试与打包

~~~powershell
Set-Location BAML
.\.venv\Scripts\python.exe -B main.py --self-test
.\.venv\Scripts\python.exe -B -m pytest -q
.\build.cmd
~~~

源码版的数据目录位于仓库根目录下的 BAML-Data。构建产物为 Windows x64 文件夹及 ZIP。发布前请复核依赖许可及分发要求。独立 Unity 测试工程需要额外的授权依赖，详见 [BAMI 说明](BAML/offline/BAMI.md)。

## Build from source

Use CPython 3.13.5 x64 on Windows. Run the first PowerShell block from the repository root to prepare the virtual environment and local PC conversion dependencies. Run the second block to test and package the application. The resulting ZIP excludes user data. See [README_EN.md](README_EN.md) for compatibility, setup and recovery.


## 免责声明

- 本项目是独立的第三方爱好者项目，与《蔚蓝档案》（Blue Archive）的开发商、发行商及其他权利方没有任何关联、合作或授权关系，也未获其认可。
- 《蔚蓝档案》的名称、角色、图像、音频及其他游戏内容的知识产权归各自权利方所有。本仓库不包含游戏本体、游戏资源或受版权保护的 Mod 文件。
- 请在遵守游戏服务条款及当地法律的前提下使用本项目。修改客户端可能违反服务条款，并可能导致账号被警告、封禁或其他处罚，相关风险由使用者自行承担。
- 第三方 Mod 由其作者提供，本项目不对其内容、合法性、安全性、兼容性或可用性负责。请只使用你有权使用的 Mod，并遵守其许可协议。
- 本项目按“现状”提供，不附带任何明示或暗示的担保；在适用法律允许的最大范围内，作者不对因使用或无法使用本项目而造成的账号处罚、数据丢失、游戏文件损坏、存档异常或其他直接或间接损失承担责任。
- 使用前请自行备份游戏安装目录、存档及 BAML-Data，并阅读使用说明。

## License

本项目采用 [GNU General Public License v3.0](LICENSE) 许可证开源。
