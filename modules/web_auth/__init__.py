# Copyright (c) 2026 Rafli.

from typing import Optional, Dict, Any
from core.base import BaseModule
from core.context import Context
from core.conversations import ConversationStep
import jwt
from datetime import datetime, timedelta, timezone

try:
    from passlib.context import CryptContext
    pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
except ImportError:
    pwd_context = None

JWT_SECRET = "CHANGE_ME_SUPER_SECRET_WCAGAAA_BETTERBOT"
ALGORITHM = "HS256"


class Module(BaseModule):
    def __init__(self, bot, manifest):
        super().__init__(bot, manifest)
        # Seed secret if not set
        if not self.retrieve("jwt_secret"):
            self.store("jwt_secret", JWT_SECRET)

    @property
    def web_schema(self):
        return [
            {
                "id": "jwt_secret",
                "type": "text", 
                "label": "JWT Encryption Secret Key",
                "default": JWT_SECRET
            }
        ]

    def on_command(self, ctx: Context) -> None:
        if ctx.command == "webregister":
            self._cmd_webregister(ctx)

    def _cmd_webregister(self, ctx: Context) -> None:
        if not pwd_context:
            ctx.reply("❌ Error: Administrator hasn't installed passlib[bcrypt]. Please run `pip install passlib[bcrypt]`")
            return
            
        steps = [
            ConversationStep(
                prompt="Langkah 1/3: Ketik nama tampilan yang ingin kamu gunakan di Web Dashboard:",
                key="name",
                validator=lambda v: (len(v) >= 3, "Nama harus memiliki minimal 3 karakter.")
            ),
            ConversationStep(
                prompt="Langkah 2/3: Masukkan alamat email-mu untuk login:",
                key="email",
                validator=lambda v: ("@" in v and "." in v, "Gunakan format email yang valid.")
            ),
            ConversationStep(
                prompt="Langkah 3/3: Ketik kata sandi (password) baru mu. Sandi ini akan dienkripsi dengan bcrypt dan tidak dapat dilihat oleh sistem:",
                key="password",
                validator=lambda v: (len(v) >= 6, "Sandi terlalu pendek, minimal 6 karakter.")
            )
        ]
        
        ctx.reply_pm("Mari buat kredensial untuk Web Dashboard milikmu.")
        
        self.bot.conversations.begin(
            user_id=ctx.user_id,
            steps=steps,
            on_complete=self._on_register_complete
        )

    def _on_register_complete(self, user_id: int, data: Dict[str, Any]) -> None:
        email = data["email"].lower()
        
        account_data = {
            "name": data["name"],
            "hash": pwd_context.hash(data["password"]),
            "role": "admin" if self.is_admin(user_id) else "member"
        }
        
        # Simpan ke storage sqlite
        self.store(f"account_{email}", account_data)
        self.send_pm(user_id, f"✅ Registrasi sukses! Silakan kunjungi dasbor web dan masuk menggunakan Email: {email}")

    # ===== API FOR WEB ROUTES ======

    def _get_secret(self) -> str:
        return self.retrieve("jwt_secret", JWT_SECRET)

    def authenticate_web_user(self, email: str, raw_password: str) -> Optional[str]:
        """Returns JWT Token string if successfully authenticated, None otherwise."""
        acc = self.retrieve(f"account_{email.lower()}")
        if not acc:
            return None
            
        # Periksa auth
        if not pwd_context or not pwd_context.verify(raw_password, acc["hash"]):
            return None

        # Buat JWT
        payload = {
            "sub": email.lower(),
            "name": acc["name"],
            "role": acc["role"],
            "exp": datetime.now(timezone.utc) + timedelta(days=7)
        }
        return jwt.encode(payload, self._get_secret(), algorithm=ALGORITHM)

    def verify_token(self, token: str) -> Optional[Dict[str, Any]]:
        """Invoked by core.web's get_current_user to validate JWT token."""
        try:
            payload = jwt.decode(token, self._get_secret(), algorithms=[ALGORITHM])
            email = payload.get("sub")
            if not email:
                return None
            # Return complete structure needed
            return {"email": email, "name": payload.get("name"), "role": payload.get("role")}
        except jwt.PyJWTError:
            return None

    # Implement hook untuk login Web Dashboard dari FastAPI custom route
    def on_web_action(self, action_name: str, payload: Dict[str, Any]) -> Any:
        # Kami mengizinkan FastAPI web server API untuk login melalui web_action 
        pass

    def cleanup(self) -> None:
        pass
