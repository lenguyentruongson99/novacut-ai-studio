"""Long-form listening studio. A job owns its files and its immutable input."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from ..config import WORKSPACE_DIR
from ..storage_manager import get_output_root, SUBFOLDER_MAP
from . import listening_render, listening_script
from .listening_cover import artwork, draw_cover

ROOT = WORKSPACE_DIR / "listening"
ART = Path(__file__).parent
PREFIX = "/api/listening"
Lang = Literal["de", "vi", "en", "fr", "es", "it", "pt", "ja", "ko", "zh"]
ID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Spoken = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=350)]


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    idea: str = Field(min_length=1, max_length=20000)
    level: Literal["A1", "A2", "B1", "B2", "C1"]
    seconds: int = Field(ge=30, le=5400, strict=True)
    lang: Lang
    second: Lang | Literal[""] = ""
    provider: Literal["local", "cloud", "ollama"] = "local"

    @model_validator(mode="after")
    def pair(self):
        if self.lang == self.second:
            raise ValueError("Hai dòng phụ đề cần khác ngôn ngữ.")
        return self


class Line(BaseModel):
    speaker: Literal["female", "male"]
    text: Spoken
    translation: str = Field(default="", max_length=350)
    chapter: Title = "1"


class Episode(BaseModel):
    title: Title
    subtitle: str = Field(default="", max_length=240)
    speakers: dict[Literal["female", "male"], Title] = Field(default_factory=dict)
    lines: list[Line] = Field(min_length=1, max_length=1500)


class Publication(Options):
    local_vi: bool = False
    natural: bool = True
    fit_voice: bool = False
    expressive: bool = Field(default=False, strict=True)
    cover_style: Literal["classic", "story"] = "story"
    languages: list[Lang] = Field(min_length=1, max_length=10)
    titles: dict[Lang, Annotated[str, StringConstraints(max_length=120)]] = Field(default_factory=dict)
    images: list[ID] = Field(default_factory=list, max_length=8)
    episode: Episode

    @model_validator(mode="after")
    def targets(self):
        if len(set(self.languages)) != len(self.languages):
            raise ValueError("Mỗi ngôn ngữ chỉ chọn một lần.")
        if self.expressive and (self.local_vi or not self.natural):
            raise ValueError("Chỉ chọn một nguồn giọng. Giọng diễn cảm cần chế độ hội thoại tự nhiên.")
        if self.fit_voice and not self.natural:
            raise ValueError("Chọn hội thoại tự nhiên để theo nhịp giọng đọc.")
        return self


def _json(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _read_job(jid: str):
    folder = ROOT / jid
    path = folder / "status.json"
    if not re.fullmatch("[a-f0-9]{32}", jid) or folder.is_symlink() or path.is_symlink():
        raise HTTPException(404, "Không tìm thấy tập.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (not isinstance(data, dict) or data.get("id") != jid
                or data.get("status") not in ("running", "done", "cancelled", "failed")
                or not isinstance(data.get("output"), str) or not data["output"]
                or not isinstance(data.get("files"), list)
                or not all(isinstance(item,dict) and isinstance(item.get("label"),str)
                           and isinstance(item.get("url"),str) for item in data["files"])):
            raise ValueError("Invalid job")
        return data
    except (OSError, ValueError):
        raise HTTPException(404, "Không tìm thấy tập.") from None


def _asset(iid):
    path = ROOT / "images" / f"{iid}.jpg"
    if path.is_symlink() or not path.is_file() or path.parent.is_symlink():
        raise HTTPException(404, "Không tìm thấy minh họa.")
    return path


def _pictures(req: Publication):
    if req.images:
        return [_asset(k) for k in req.images]
    return [ART / (name + ".png") for name in ("station","reflection","portrait","album")
            if (ART / (name + ".png")).is_file()]


def _title(req, language, episode):
    title = req.titles.get(language, "").strip()
    if title: return title
    if language == req.lang: return episode["title"]
    if language == req.second and episode.get("subtitle"): return episode["subtitle"]
    return listening_script.translate_title(episode["title"], language)


def _write(req: Options, progress):
    args = req.idea, req.level, req.lang, req.second, req.seconds
    if req.provider == "local" and (req.lang not in ("de","vi") or req.second not in ("", "de","vi")):
        original = listening_script.write_episode(req.idea, req.level, "de","vi",req.seconds)
        return listening_script.translate_episode(original, req.lang, req.second, progress)
    return listening_script.write_episode(*args, req.provider, progress)


def _version(episode, lang, second, progress):
    if lang == episode["lang"] and (not second or all(t["translation"].strip() for t in episode["lines"])):
        return episode.copy()
    return listening_script.translate_episode(episode,lang,second,progress)


class Job:
    def __init__(self, kind, req):
        self.id = uuid.uuid4().hex
        self.folder = ROOT / self.id
        self.folder.mkdir(parents=True, exist_ok=False)
        self.output = get_output_root() / SUBFOLDER_MAP["edited"] / ("Podcast_" + self.id)
        self.kind, self.req = kind, req
        self.cancelled = False
        self.state = dict(id=self.id, kind=kind, status="running", progress=0, message="Đang chuẩn bị…",
                          config=req.model_dump(exclude={"episode"}), files=[], created=time.time())
        if isinstance(req, Publication):
            self.state["episode"] = dict(req.episode.model_dump(),lang=req.lang,second=req.second)
        self.save()

    def save(self):
        _json(self.folder / "status.json", dict(self.state, output=str(self.output)))

    def check(self):
        if self.cancelled: raise asyncio.CancelledError()

    def advance(self, percentage, message):
        self.check()
        self.state.update(progress=int(min(99,max(0,percentage))),message=message)

    def publish(self, src: Path, name: str):
        self.check()
        self.output.mkdir(parents=True,exist_ok=True)
        dst = self.output / name
        if dst.exists() or dst.is_symlink() or self.output.is_symlink():
            raise ValueError("Thư mục xuất đã thay đổi. Hãy tạo lại tập.")
        shutil.move(str(src),str(dst))
        self.state["files"].append({"label":name,"url":f"{PREFIX}/jobs/{self.id}/files/{name}"})
        self.save()

    async def run(self):
        try:
            if self.kind == "draft":
                raw = await asyncio.to_thread(_write, self.req, self.advance)
                self.check()
                data = Episode.model_validate(raw).model_dump()
                self.state["episode"] = dict(data,lang=self.req.lang,second=self.req.second)
                _json(self.folder/"episode.json", self.state["episode"])
                self.publish(self.folder/"episode.json", "NovaCut-script.json")
            else:
                await self.localize()
            self.check()
            messages = {"draft": "Đã viết xong kịch bản.",
                        "preview": "Đã tạo bản nghe thử bằng giọng AI. Bấm phát để kiểm tra hai vai."}
            if self.kind == "render" and self.state.get("durations"):
                times = [f"{code.upper()} {round(sec)//60}:{round(sec)%60:02}"
                         for code,sec in self.state["durations"].items()]
                messages["render"] = "Đã lưu video với giọng AI · " + " · ".join(times)
            self.state.update(status="done", progress=100, message=messages.get(
                self.kind, "Đã lưu kết quả trong thư mục video đã chỉnh sửa."))
        except asyncio.CancelledError:
            self.state.update(status="cancelled",message="Đã dừng. Bạn vẫn có thể tải các tệp đã hoàn tất.")
        except ValidationError:
            self.state.update(status="failed",message="Cấu trúc kịch bản chưa đúng. Kiểm tra tiêu đề, chương và độ dài từng câu.")
        except (ValueError, HTTPException) as exc:
            msg = exc.detail if isinstance(exc, HTTPException) else str(exc)
            self.state.update(status="failed",message=str(msg)[:400])
        except Exception:
            self.state.update(status="failed",message="Chưa xuất được tập. Kiểm tra kết nối, dung lượng và thư mục lưu.")
        finally:
            self.save()

    async def localize(self):
        req, episode = self.req, self.state["episode"]
        if self.kind == "preview":
            lang = req.languages[0]
            sample = dict(episode, lines=episode["lines"][:4])
            # Audition only the requested spoken track. No artwork, subtitle
            # translation, or expensive processing of the remaining chapters.
            if lang == req.second and all(t["translation"].strip() for t in sample["lines"]):
                sample["lines"] = [dict(t, text=t["translation"]) for t in sample["lines"]]
                sample["lang"] = lang
            elif lang != req.lang:
                sample = await asyncio.to_thread(_version, sample, lang, "",
                                                 lambda p,m: self.advance(p * .15, m))
            self.check()
            await listening_render.render_preview(
                sample, lang, req.level, self.folder,
                lambda n, t, m: self.advance(15 + n * 84 / max(1,t), m),
                lambda: self.cancelled, voice_cache=ROOT, local_vi=req.local_vi and lang == "vi",
                natural=req.natural, expressive=req.expressive)
            self.publish(self.folder / "preview.wav", f"NovaCut-{req.level}-{lang}-preview.wav")
            return
        pics = _pictures(req)
        total = len(req.languages)
        for idx, lang in enumerate(req.languages):
            self.check()
            def update(part,note):
                self.advance((idx + part/100)*100/total, f"{lang.upper()} · {idx+1}/{total} · {note}")
            prefix = f"NovaCut-{req.level}-{lang}"
            update(1,"Chuẩn bị tiêu đề và minh họa…")
            if self.kind == "render":
                # When swapping tracks, the old spoken text becomes the translation.
                second = req.lang if req.second == lang else req.second
                content = await asyncio.to_thread(_version,episode,lang,second,lambda p,m:update(p*.14,m))
                title = req.titles.get(lang,"").strip() or content["title"]
                content["title"] = title
            else:
                title = await asyncio.to_thread(_title,req,lang,episode)
            self.check()
            cover = self.folder / (lang+".jpg")
            source = ART / "story.png" if req.cover_style == "story" and not req.images else pics[0]
            await asyncio.to_thread(draw_cover, source, cover, lang, req.level, title, style=req.cover_style)
            self.publish(cover,prefix+".jpg")
            if self.kind == "covers": continue
            _json(self.folder/"script.json", content)
            self.publish(self.folder/"script.json",prefix+".json")
            dest = self.folder / lang
            dest.mkdir(exist_ok=True)
            duration = await listening_render.render_episode(
                content,lang,second,req.level,req.seconds,pics,dest,
                lambda n,t,m:update(15+84*n/max(t,1),m),lambda:self.cancelled,
                voice_cache=ROOT, local_vi=req.local_vi and lang == "vi",
                natural=req.natural, expressive=req.expressive, fit_voice=req.fit_voice)
            if duration:
                self.state.setdefault("durations",{})[lang] = duration
            for ext in ("srt","mp4"):
                self.publish(dest/("movie.mp4" if ext=="mp4" else "subtitles.srt"),prefix+"."+ext)


@asynccontextmanager
async def _lifetime(app):
    app.state.listening_active = {}
    try:
        yield
    finally:
        tasks = []
        for job, task in list(app.state.listening_active.values()):
            job.cancelled = True
            tasks.append(task)
        if tasks:
            await asyncio.gather(*tasks,return_exceptions=True)


router = APIRouter(prefix=PREFIX,tags=["Podcast"],lifespan=_lifetime)


def _start(request,kind,req):
    active = request.app.state.listening_active
    if active:
        raise HTTPException(409,"Đang xử lý một tập. Chờ hoàn tất hoặc dừng tập đang chạy.")
    if kind == "render" and not req.fit_voice and req.seconds > 32*len(req.episode.lines):
        raise HTTPException(422,"Kịch bản quá ngắn. Hãy thêm câu hoặc giảm thời lượng.")
    if kind == "preview" and len(req.languages) != 1:
        raise HTTPException(422,"Chọn một ngôn ngữ để nghe thử.")
    if kind == "covers" and req.expressive:
        raise HTTPException(422,"Chế độ ảnh bìa không sử dụng giọng đọc.")
    if kind in ("render", "covers"): _pictures(req)
    job = Job(kind,req)
    task = asyncio.create_task(job.run())
    active[job.id] = (job,task)
    task.add_done_callback(lambda _:active.pop(job.id,None))
    return job.state


@router.post("/draft",status_code=202)
async def draft(request:Request, req:Options):
    return _start(request,"draft",req)


@router.post("/covers",status_code=202)
async def covers(request:Request, req:Publication):
    return _start(request,"covers",req)


@router.post("/render",status_code=202)
async def render(request:Request, req:Publication):
    return _start(request,"render",req)


@router.post("/preview",status_code=202)
async def preview(request:Request, req:Publication):
    return _start(request,"preview",req)


def _status(request,jid):
    active=request.app.state.listening_active
    if jid in active: return active[jid][0].state
    item=_read_job(jid)
    item.pop("output",None)
    if item["status"]=="running":
        item.update(status="failed",message="NovaCut đã khởi động lại. Mở kịch bản và xuất lại để dùng các câu đã thu.")
    return item


@router.get("/jobs")
def history(request:Request):
    if not ROOT.is_dir(): return []
    result=[]
    recent = sorted((p for p in ROOT.glob("*/status.json") if re.fullmatch("[a-f0-9]{32}",p.parent.name)
                     and not p.is_symlink() and not p.parent.is_symlink()),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    for p in recent[:50]:
        try:
            result.append({k:v for k,v in _status(request,p.parent.name).items() if k!="episode"})
        except HTTPException:
            continue
    return result


@router.get("/jobs/{jid}")
async def job(request:Request,jid:ID):
    return _status(request,jid)


@router.post("/jobs/{jid}/cancel")
async def cancel(request:Request,jid:ID):
    current = request.app.state.listening_active.get(jid)
    if current:
        current[0].cancelled=True
        current[0].state["message"]="Đang dừng sau thao tác hiện tại…"
    return _status(request,jid)


@router.get("/jobs/{jid}/files/{name}")
def file(jid:ID,name:str,download:bool=False):
    data = _read_job(jid)
    folder = Path(data["output"])
    path = folder/name
    if (not re.fullmatch(r"NovaCut-[a-zA-Z0-9-]+\.(?:jpg|mp4|srt|json|wav)",name)
            or folder.name!="Podcast_"+jid or folder.is_symlink() or path.is_symlink() or not path.is_file()
            or not any(file["label"]==name for file in data["files"])):
        raise HTTPException(404,"Tệp đã được di chuyển hoặc không tồn tại.")
    return FileResponse(path,filename=name,content_disposition_type="attachment" if download else "inline",
                        media_type={".mp4":"video/mp4",".jpg":"image/jpeg",".json":"application/json",
                                    ".srt":"application/x-subrip", ".wav":"audio/wav"}[path.suffix])


@router.post("/images")
async def add_image(request:Request):
    limit=12*1024**2
    buf=bytearray()
    async for chunk in request.stream():
        if len(buf)+len(chunk)>limit:
            raise HTTPException(413,"Ảnh cần nhỏ hơn hoặc bằng 12 MiB.")
        buf.extend(chunk)
    folder=ROOT/"images"
    if folder.is_symlink(): raise HTTPException(400,"Thư mục ảnh không hợp lệ.")
    folder.mkdir(parents=True,exist_ok=True)
    iid=uuid.uuid4().hex
    source=folder/(iid+".upload")
    dest=folder/(iid+".jpg")
    def check():
        try:
            with source.open("xb") as stream: stream.write(buf)
            image=artwork(source)
            image.save(dest,"JPEG",quality=96,subsampling=0)
        finally:
            source.unlink(missing_ok=True)
    try:
        await asyncio.to_thread(check)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from None
    return {"id":iid,"url":f"{PREFIX}/images/{iid}"}


@router.get("/images/{iid}")
def picture(iid:ID):
    return FileResponse(_asset(iid), media_type="image/jpeg")


@router.get("/art/station")
def station():
    return FileResponse(ART/"station.png",media_type="image/png")


@router.get("/art/story")
def story():
    return FileResponse(ART/"story.png", media_type="image/png")


@router.get("/art/font")
def display_font():
    return FileResponse(ART/"Montserrat.ttf", media_type="font/ttf")
