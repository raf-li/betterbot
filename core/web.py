# Copyright (c) 2026 Rafli.
# Author: Rafli (Fli)
# Copyright: © 2026 Rafli.

"""
core/web.py — Background FastAPI server for the BetterBot Web Dashboard.
Runs completely asynchronous via uvicorn in a dedicated worker thread to ensure
that SDK main thread operations are unblocked.
"""

from __future__ import annotations

import os
import threading
import logging
from typing import TYPE_CHECKING, Any, Dict, List

import uvicorn
from fastapi import FastAPI, APIRouter, Request, HTTPException, Security, Depends
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

if TYPE_CHECKING:
    from core.engine import BotEngine

log = logging.getLogger("core.web")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


class AccountModel(BaseModel):
    """Payload for creating or updating a TeamTalk user account."""
    username:     str
    password:     str = ""
    user_type:    int = 1   # 1 = regular, 2 = admin
    note:         str = ""
    init_channel: str = ""


class BroadcastModel(BaseModel):
    """Payload for a server-wide broadcast message."""
    message: str


class ChannelMessageModel(BaseModel):
    """Payload for a message sent to a specific channel."""
    channel_id: int
    message:    str


class CreateChannelModel(BaseModel):
    """Payload for creating a new channel."""
    name:       str
    parent_id:  int = 1        # default: root channel
    topic:      str = ""
    password:   str = ""
    max_users:  int = 200
    permanent:  bool = False


class MoveUserModel(BaseModel):
    """Payload for moving a user to a channel."""
    channel_id: int


class WebServer:
    def __init__(self, bot: "BotEngine") -> None:
        self.bot = bot
        self.app = FastAPI(
            title="BetterBot Web Control Panel",
            description="API Interface for module hot-reloads and WCAG AAA dynamic settings.",
            version="1.0.0",
            docs_url="/docs", redoc_url="/redoc"
        )
        
        self.app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )
        
        self._setup_routes()
        
        # Mount the SPA Frontend statically
        web_dir = os.path.join(os.getcwd(), "web")
        if not os.path.exists(web_dir):
            os.makedirs(web_dir) # Make it so developer doesn't get error
            
        self.app.mount("/", StaticFiles(directory=web_dir, html=True), name="static")
        self._thread: threading.Thread | None = None

    def start(self, host: str = "0.0.0.0", port: int = 8080) -> None:
        """Starts the FastAPI Uvicorn server in a background daemon thread."""
        def run_server():
            log.info(f"Starting Web Control Panel on http://{host}:{port}")
            uvicorn.run(self.app, host=host, port=port, log_config=None)

        self._thread = threading.Thread(target=run_server, name="WebServerThread", daemon=True)
        self._thread.start()

    def _get_current_user(self, request: Request, token: str = Depends(oauth2_scheme)) -> Dict[str, Any]:
        """
        Validates JWT authentication via the `web_auth` module's verify_token if present.
        If `web_auth` is not loaded or token is invalid, throws 401.
        """
        web_auth = self.bot.loader.get_all_modules().get("web_auth")
        if not web_auth:
            raise HTTPException(status_code=500, detail="Web Auth module is not loaded.")
        
        try:
            # We call the verify method explicitly registered publicly on web_auth
            user = getattr(web_auth, "verify_token")(token)
            if not user:
                raise HTTPException(status_code=401, detail="Invalid Authentication Token")
            return user
        except Exception as e:
            raise HTTPException(status_code=401, detail=f"Unauthorized: {e}")

    def _setup_routes(self) -> None:
        api_router = APIRouter(prefix="/api")

        @api_router.get("/status")
        async def get_status():
            import core
            import time
            from core.updater import get_update_available

            uptime_seconds = int(time.time() - getattr(self.bot, "start_time", time.time()))
            
            tt_stats = {}
            try:
                users    = self.bot.getServerUsers()
                channels = self.bot.getServerChannels()
                props    = self.bot.getServerProperties()
                tt_stats["users"]       = len(users)
                tt_stats["channels"]    = len(channels)
                tt_stats["server_name"] = str(props.szServerName) if props else "Unknown"
            except Exception as ex:
                log.debug(f"tt_stats fetch error: {ex}")

            update_available = get_update_available()

            return {
                "bot_state": self.bot.state.value,
                "core_version": core.__version__,
                "update_available": update_available,
                "uptime": uptime_seconds,
                "modules_loaded": len(self.bot.loader.get_all_modules()),
                "tt_stats": tt_stats
            }

        @api_router.post("/engine/action/{action_name}", dependencies=[Depends(self._get_current_user)])
        async def run_engine_action(action_name: str):
            if action_name == "reload_config":
                success = hasattr(self.bot, "reload_config") and self.bot.reload_config()
                return {"success": success, "message": "Config reloaded" if success else "Failed to reload config"}
            elif action_name == "check_updates":
                from core.updater import check_now
                has_update = check_now()
                return {"success": True, "update_available": has_update,
                        "message": "Update available!" if has_update else "Already up to date."}
            elif action_name == "clean_memory":
                import gc
                collected = gc.collect()
                return {"success": True, "message": f"Successfully freed {collected} objects from memory."}
            elif action_name == "update_core":
                try:
                    open(".update_pending", "w").close()
                    import threading
                    threading.Timer(1.0, self.bot._stop_event.set).start()
                    return {"success": True, "message": "Update flag set. Bot is shutting down to apply update. Please restart the bot process."}
                except Exception as e:
                    raise HTTPException(500, f"Failed to schedule update: {e}")
            elif action_name == "shutdown":
                self.bot._stop_event.set()
                return {"success": True, "message": "Shutting down BotEngine..."}
            else:
                raise HTTPException(400, "Unknown engine action")

        # ── Dashboard & Module Endpoints (Protected by JWT Auth) ── #

        @api_router.post("/auth/login")
        async def login(form_data: OAuth2PasswordRequestForm = Depends()):
            web_auth = self.bot.loader.get_all_modules().get("web_auth")
            if not web_auth:
                raise HTTPException(status_code=500, detail="Web Auth module is disabled.")
            
            token = web_auth.authenticate_web_user(form_data.username, form_data.password)
            if not token:
                raise HTTPException(status_code=400, detail="Incorrect email or password.")
            
            return {"access_token": token, "token_type": "bearer"}

        @api_router.get("/modules", dependencies=[Depends(self._get_current_user)])
        async def list_modules():
            modules = self.bot.loader.get_all_modules()
            circuits = self.bot.loader.get_circuit_status()
            res = []
            for name, m in modules.items():
                res.append({
                    "folder": name,
                    "name": m.name,
                    "version": m.version,
                    "description": m.manifest.get("description", ""),
                    "commands": m.commands,
                    "suspended": circuits.get(name, False),
                    "has_web_schema": hasattr(m, "web_schema") and bool(m.web_schema)
                })
            return res

        @api_router.get("/modules/{folder}/config", dependencies=[Depends(self._get_current_user)])
        async def get_module_config(folder: str):
            module = self.bot.loader.get_all_modules().get(folder)
            if not module:
                raise HTTPException(404, "Module not found")
            if not hasattr(module, "web_schema"):
                raise HTTPException(400, "Module does not support web configuration interfaces")
            
            schema = module.web_schema
            current_values = {}
            for field in schema:
                key = field.get("id")
                if key:
                    current_values[key] = module.retrieve(key, field.get("default", ""))
                    
            return {"schema": schema, "values": current_values}

        @api_router.post("/modules/{folder}/config", dependencies=[Depends(self._get_current_user)])
        async def save_module_config(folder: str, request: Request):
            module = self.bot.loader.get_all_modules().get(folder)
            if not module:
                raise HTTPException(404, "Module not found")
            if not hasattr(module, "on_web_config_saved"):
                raise HTTPException(400, "Module does not support web configuration interfaces")
            
            data = await request.json()
            for k, v in data.items():
                module.store(k, v)
                
            try:
                module.on_web_config_saved(data)
                return {"success": True, "message": "Configuration saved"}
            except Exception as e:
                log.exception(f"Error saving web config for {folder}: {e}")
                raise HTTPException(500, detail=str(e))

        @api_router.post("/modules/{folder}/action/{action_name}", dependencies=[Depends(self._get_current_user)])
        async def run_module_action(folder: str, action_name: str, request: Request):
            module = self.bot.loader.get_all_modules().get(folder)
            if not module:
                raise HTTPException(404, "Module not found")
            if not hasattr(module, "on_web_action"):
                raise HTTPException(400, "Module does not support custom web actions")
                
            payload = await request.json() if request.headers.get("content-length", "0") != "0" else {}
            try:
                res = module.on_web_action(action_name, payload)
                return {"success": True, "data": res}
            except Exception as e:
                log.exception(f"Error running web action {action_name} for {folder}: {e}")
                raise HTTPException(500, detail=str(e))

        # ── Server Management Endpoints ──────────────────────────────────────── #

        @api_router.get("/server/users", dependencies=[Depends(self._get_current_user)])
        async def get_online_users():
            """Returns all currently online users on the TeamTalk server."""
            try:
                users    = self.bot.getServerUsers()
                channels = {int(c.nChannelID): str(c.szName) for c in self.bot.getServerChannels()}
                result   = []
                for u in users:
                    cid = int(u.nChannelID)
                    result.append({
                        "user_id":      int(u.nUserID),
                        "username":     str(u.szUsername),
                        "nickname":     str(u.szNickname),
                        "channel_id":   cid,
                        "channel_name": channels.get(cid, f"#{cid}"),
                        "user_type":    int(u.uUserType),
                        "ip":           str(u.szIPAddress) if hasattr(u, "szIPAddress") else "",
                    })
                return result
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/users/{user_id}/kick", dependencies=[Depends(self._get_current_user)])
        async def kick_user(user_id: int):
            """Kicks a user from the server."""
            try:
                self.bot.doKickUser(user_id, 0)
                return {"success": True, "message": f"User {user_id} kicked."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/users/{user_id}/ban", dependencies=[Depends(self._get_current_user)])
        async def ban_user(user_id: int):
            """Bans a user from the server."""
            try:
                self.bot.doBanUser(user_id, 0)
                return {"success": True, "message": f"User {user_id} banned."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/users/{user_id}/move", dependencies=[Depends(self._get_current_user)])
        async def move_user(user_id: int, body: MoveUserModel):
            """Moves a user to a specified channel."""
            try:
                self.bot.doMoveUser(user_id, body.channel_id)
                return {"success": True, "message": f"User {user_id} moved to channel {body.channel_id}."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.get("/server/channels", dependencies=[Depends(self._get_current_user)])
        async def get_channels():
            """Returns all channels currently on the TeamTalk server."""
            try:
                channels = self.bot.getServerChannels()
                return [
                    {
                        "channel_id": int(c.nChannelID),
                        "parent_id":  int(c.nParentID),
                        "name":       str(c.szName),
                        "topic":      str(c.szTopic),
                        "max_users":  int(c.nMaxUsers),
                        "protected":  bool(c.bPassword),
                        "permanent":  bool(c.uChannelType & 0x0001),
                    }
                    for c in channels
                ]
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/channels", dependencies=[Depends(self._get_current_user)])
        async def create_channel(body: CreateChannelModel):
            """Creates a new channel on the TeamTalk server."""
            try:
                from TeamTalkPy.TeamTalk5 import Channel, ChannelType
                ch = Channel()
                ch.nParentID    = body.parent_id
                ch.szName       = body.name
                ch.szTopic      = body.topic
                ch.szPassword   = body.password
                ch.bPassword    = bool(body.password)
                ch.nMaxUsers    = body.max_users
                ch.uChannelType = (ChannelType.CHANNEL_PERMANENT if body.permanent
                                   else ChannelType.CHANNEL_DEFAULT)
                self.bot.doMakeChannel(ch)
                return {"success": True, "message": f"Channel '{body.name}' created."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.delete("/server/channels/{channel_id}", dependencies=[Depends(self._get_current_user)])
        async def delete_channel(channel_id: int):
            """Removes a channel from the TeamTalk server."""
            try:
                self.bot.doRemoveChannel(channel_id)
                return {"success": True, "message": f"Channel {channel_id} deleted."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/message/broadcast", dependencies=[Depends(self._get_current_user)])
        async def broadcast_message(body: BroadcastModel):
            """Sends a broadcast message to all users on the server."""
            try:
                from TeamTalkPy.TeamTalk5 import TextMessage, TextMsgType
                msg = TextMessage()
                msg.nMsgType  = TextMsgType.MSGTYPE_BROADCAST
                msg.szMessage = body.message
                self.bot.doTextMessage(msg)
                return {"success": True, "message": "Broadcast sent."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/message/channel", dependencies=[Depends(self._get_current_user)])
        async def channel_message(body: ChannelMessageModel):
            """Sends a message to a specific channel (or all channels if channel_id=0)."""
            try:
                from TeamTalkPy.TeamTalk5 import TextMessage, TextMsgType
                targets = []
                if body.channel_id == 0:
                    # Send to every channel
                    targets = [int(c.nChannelID) for c in self.bot.getServerChannels()]
                else:
                    targets = [body.channel_id]

                for cid in targets:
                    msg = TextMessage()
                    msg.nMsgType   = TextMsgType.MSGTYPE_CHANNEL
                    msg.nChannelID = cid
                    msg.szMessage  = body.message
                    self.bot.doTextMessage(msg)

                label = "all channels" if body.channel_id == 0 else f"channel {body.channel_id}"
                return {"success": True, "message": f"Message sent to {label}."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.get("/server/accounts", dependencies=[Depends(self._get_current_user)])
        async def get_user_accounts():
            """Fetches all registered user accounts from the TeamTalk server."""
            try:
                accounts = self.bot.fetch_user_accounts(timeout=4.0)
                return accounts
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.post("/server/accounts", dependencies=[Depends(self._get_current_user)])
        async def create_or_update_account(body: AccountModel):
            """Creates or updates a user account on the TT server."""
            try:
                from TeamTalkPy.TeamTalk5 import UserAccount
                acc = UserAccount()
                acc.szUsername   = body.username
                acc.szPassword   = body.password
                acc.uUserType    = body.user_type
                acc.szNote       = body.note
                acc.szInitChannel = body.init_channel
                self.bot.doNewUserAccount(acc)
                return {"success": True, "message": f"Account '{body.username}' saved."}
            except Exception as e:
                raise HTTPException(500, str(e))

        @api_router.delete("/server/accounts/{username}", dependencies=[Depends(self._get_current_user)])
        async def delete_account(username: str):
            """Deletes a registered user account from the TT server."""
            try:
                self.bot.doDeleteUserAccount(username)
                return {"success": True, "message": f"Account '{username}' deleted."}
            except Exception as e:
                raise HTTPException(500, str(e))

        # ── Module Store Endpoints ─────────────────────────────────────────── #

        @api_router.get("/store/registry", dependencies=[Depends(self._get_current_user)])
        async def get_store_registry():
            """Fetches the remote module registry from GitHub."""
            try:
                registry = self.bot.store.fetch_registry()
                # Annotate each entry with local install status and local version
                installed = self.bot.loader.get_all_modules()
                manifests = self.bot.loader._manifests
                for entry in registry:
                    folder = entry["folder"]
                    entry["installed"] = folder in installed or (self.bot.store._modules_dir / folder).exists()
                    entry["active"] = folder in installed
                    local_manifest = manifests.get(folder)
                    entry["local_version"] = local_manifest["version"] if local_manifest else None

                    # Only flag update if store version is strictly NEWER than local
                    if entry["installed"] and entry["local_version"]:
                        try:
                            store_ver = tuple(map(int, entry["version"].split(".")))
                            local_ver = tuple(map(int, entry["local_version"].split(".")))
                            entry["update_available"] = store_ver > local_ver
                        except ValueError:
                            entry["update_available"] = False
                    else:
                        entry["update_available"] = False
                return registry
            except RuntimeError as e:
                raise HTTPException(503, str(e))

        @api_router.post("/store/install/{folder}", dependencies=[Depends(self._get_current_user)])
        async def store_install(folder: str):
            try:
                result = self.bot.store.install_module(folder)
                return result
            except RuntimeError as e:
                raise HTTPException(503, str(e))

        @api_router.post("/store/update/{folder}", dependencies=[Depends(self._get_current_user)])
        async def store_update(folder: str):
            try:
                result = self.bot.store.update_module(folder)
                return result
            except RuntimeError as e:
                raise HTTPException(503, str(e))

        @api_router.delete("/store/delete/{folder}", dependencies=[Depends(self._get_current_user)])
        async def store_delete(folder: str):
            result = self.bot.store.delete_module(folder)
            return result

        @api_router.post("/modules/{folder}/toggle", dependencies=[Depends(self._get_current_user)])
        async def toggle_module(folder: str):
            result = self.bot.store.toggle_module(folder)
            return result

        # Add the router explicitly attached to App
        self.app.include_router(api_router)
