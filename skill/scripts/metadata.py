"""Local video NFO indexing. No network metadata services, image analysis or media edits."""
import argparse
import concurrent.futures
import ctypes
import datetime as dt
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET

VIDEO = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".wmv", ".webm", ".mpg", ".mpeg", ".ts", ".mts", ".m2ts", ".flv", ".3gp", ".vob", ".ogv", ".divx"}
TECH = re.compile(r"\s*(?:\[(?:\d{3,4}p|[Hh]26[45])\]|(?:[_ -]+(?:\d{3,4}p|[Hh]26[45]|[Xx]26[45]|HEVC|WEB[- ]?DL|BluRay)))\s*$", re.I)
NAME = re.compile(r"^[^\W\d_][\w'’.-]*(?: [^\W\d_][\w'’.-]*){1,2}$", re.UNICODE)
NOT_NAME = {"only", "fans", "video", "clip", "part", "tape", "episode", "season", "studio", "official", "full", "raw", "collection", "quality", "sample", "preview", "and", "the", "with", "movie", "show", "scene", "compilation"}
def clean(s):
    return "".join(c for c in str(s or "") if c in "\t\n\r" or (ord(c)>=32 and not 0xD800<=ord(c)<=0xDFFF and ord(c) not in (0xFFFE,0xFFFF))).strip()
def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKC",s).casefold() if c.isalnum())
def compact_name(s):
    return re.sub(r"(?<=[a-z])(?=[A-Z])"," ", s).strip()
def plausible_name(s):
    bits=s.split()
    return bool(NAME.fullmatch(s) and all(x[0].isupper() for x in bits) and not any(x.casefold() in NOT_NAME for x in bits) and not any(ch.isdigit() for ch in s))
def split_names(s):
    return [x.strip() for x in re.split(r"\s*(?:[;&,+]|\band\b)\s*", s, flags=re.I) if x.strip()]
def distinct(values):
    return list(dict.fromkeys(x for x in values if x))
def known_in(text, aliases):
    # Token boundaries prevent matching names inside other words. Joined alias may be explicit.
    tokens = re.findall(r"[^\W_]+(?:['’][^\W_]+)?", text, re.UNICODE)
    found=[]
    for i in range(len(tokens)):
        for j in range(i+1,min(i+5,len(tokens))+1):
            a=aliases.get(norm(" ".join(tokens[i:j])))
            if a and a not in found: found.append(a)
    return found
def guess(path, tags, dictionary):
    tags={k.casefold():clean(v) for k,v in tags.items() if isinstance(v,str)}
    base=path.stem
    title=base
    while (new:=TECH.sub("", title))!=title: title=new
    title=tags.get("title") or title.strip(" _-") or base
    studios=dictionary.get("studios", {}); actors=dictionary.get("actors", {})
    studio=tags.get("studio") or tags.get("production_company") or tags.get("publisher") or ""
    if not studio:
        # A studio known from the dictionary can be supported by explicit source labels, not an actor tag alone.
        matches=distinct(studios.get(norm(tags.get(k,""))) for k in ("show","album_artist","artist","album","organization"))
        if len(matches)==1:studio=matches[0]
        if not studio:
            # Match only an initial studio label or bracketed prefix, not arbitrary mentions in a title.
            m=re.match(r"^\[([^\]]+)\]|^(.+?)(?:\s+[-–—]\s+|_)",base)
            label=(m.group(1) or m.group(2)) if m else ""
            studio=studios.get(norm(label),"")
            if not studio:
                leading=known_in(base[:100],studios)
                if len(leading)==1 and norm(base).startswith(norm(leading[0])):studio=leading[0]
    cast=[]
    for key in ("actor","actors","cast"):
        cast.extend(split_names(tags.get(key,"")))
    cast=[actors.get(norm(x),x) for x in cast if 0<len(x)<=100]
    # Known performer in an explicit filename token. Only use the basename, not creator folders.
    cast.extend(known_in(base,actors))
    if studio:cast=[x for x in cast if norm(x)!=norm(studio)]
    # Explicit lists of names (not sentences) in the title or delimited release field.
    candidate=tags.get("title") or title
    if studio:
        candidate=re.sub(r"^\[?"+re.escape(studio)+r"\]?\s*[-–—_]?\s*","",candidate,flags=re.I)
    candidate=re.sub(r"^\d+\s*[-–—]\s*","",candidate)
    for segment in re.split(r"\s+[-–—]\s+|_",candidate):
        names=split_names(segment)
        explicit_list = len(names)>=2 and all(plausible_name(compact_name(n)) or norm(n) in actors for n in names)
        known_source_list = bool(studio and tags.get("title") and len(names)>=2 and
                                 all(re.fullmatch(r"[A-Z][a-z]{2,25}",n) or plausible_name(n) for n in names))
        if explicit_list or known_source_list:
            cast.extend(actors.get(norm(n),compact_name(n)) for n in names)
    # Exact metadata remains authoritative. Don't turn creation_time into a release date.
    date=tags.get("date",""); year=""; released=""
    if re.fullmatch(r"\d{4}",date):year=date
    elif re.match(r"^\d{4}-\d{2}-\d{2}",date):
        try:released=dt.date.fromisoformat(date[:10]).isoformat();year=released[:4]
        except ValueError:pass
    plot=next((tags[k] for k in ("synopsis","description","summary","comment") if tags.get(k) and not re.fullmatch(r"https?://\S+",tags[k])), "")
    platform = ["OnlyFans"] if re.search(r"only[ _-]?fans",str(path),re.I) else []
    return dict(title=title,studio=studio,actors=distinct(cast),year=year,released=released,plot=plot,genre=tags.get("genre",""),director=tags.get("director",""),producer=tags.get("producer",""),tags=platform)
def xml_bytes(path, info, dictionary, overrides):
    tags=info.get("format",{}).get("tags",{})
    d=guess(path,tags,dictionary);d.update(overrides or {})
    n=ET.Element("movie")
    def add(parent,key,value):
        if clean(value):ET.SubElement(parent,key).text=clean(value)
    for xmlkey,key in (("title","title"),("studio","studio"),("year","year"),("premiered","released"),("plot","plot"),("genre","genre"),("director","director"),("producer","producer")):add(n,xmlkey,d.get(key))
    for person in d["actors"]:add(ET.SubElement(n,"actor"),"name",person)
    for tag in d.get("tags",[]):add(n,"tag",tag)
    fi=ET.SubElement(ET.SubElement(n,"fileinfo"),"streamdetails")
    streams=info.get("streams",[])
    vid=next((x for x in streams if x.get("codec_type")=="video" and not x.get("disposition",{}).get("attached_pic")),None)
    if not vid:raise ValueError("No video stream")
    v=ET.SubElement(fi,"video")
    for k in ("width","height"):add(v,k,vid.get(k))
    add(v,"codec",vid.get("codec_name"))
    try: add(v,"durationinseconds",round(float(info.get("format",{}).get("duration",""))))
    except (ValueError,TypeError):pass
    audio=next((x for x in streams if x.get("codec_type")=="audio"),None)
    if audio:
        a=ET.SubElement(fi,"audio");add(a,"codec",audio.get("codec_name"));add(a,"channels",audio.get("channels"))
    ET.indent(n,space="  ")
    raw=ET.tostring(n,encoding="utf-8",xml_declaration=True);ET.fromstring(raw)
    return raw,d
def exclusive_publish(path, raw):
    # Use a fully written same-directory temp followed by exclusive rename (macOS) or link.
    fd,tmp=tempfile.mkstemp(prefix=".video-nfo-",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        if sys_platform_darwin():
            libc=ctypes.CDLL(None,use_errno=True)
            rename=libc.renamex_np;rename.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint];rename.restype=ctypes.c_int
            if rename(os.fsencode(tmp),os.fsencode(path),4)==0:tmp=None
            else:
                err=ctypes.get_errno()
                if err==errno.EEXIST:raise FileExistsError(path)
                if err not in (errno.ENOTSUP,errno.EINVAL,errno.ENOSYS,errno.EPERM):raise OSError(err,os.strerror(err))
        if tmp:
            try:os.link(tmp,path)
            except OSError as e:
                if e.errno not in (errno.ENOTSUP,errno.EINVAL,errno.ENOSYS,errno.EPERM,errno.EXDEV):raise
                # Some SMB shares support neither exclusive rename nor hard links.
                # Create exclusively, never replace an existing NFO. If the write
                # raises on close, accept only an exact byte-for-byte readback.
                identity=None
                try:
                    with path.open("xb") as f:
                        st=os.fstat(f.fileno());identity=(st.st_dev,st.st_ino)
                        f.write(raw);f.flush();os.fsync(f.fileno())
                except OSError:
                    if identity is None:raise
                    try:
                        if path.read_bytes()==raw:return
                        st=path.stat()
                        if (st.st_dev,st.st_ino)==identity:path.unlink()
                    except OSError:pass
                    raise
        if path.read_bytes()!=raw:raise OSError("NFO readback mismatch")
    finally:
        if tmp:
            try:os.unlink(tmp)
            except FileNotFoundError:pass
def sys_platform_darwin():
    import sys
    return sys.platform=="darwin"
def load(path, default):
    try: return json.loads(path.read_text())
    except FileNotFoundError:return default
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,p=tempfile.mkstemp(dir=path.parent,prefix=".metadata-",suffix=".json")
    with os.fdopen(fd,"w") as f:json.dump(data,f,ensure_ascii=False)
    os.replace(p,path)
def inventory(root):
    """Kinds come from the folder listing itself: asking about each file again is a slow round trip on a network share."""
    candidates=[];existing=conflicts=total=0;errors=[];stack=[Path(root)]
    while stack:
        folder=stack.pop()
        try:
            with os.scandir(folder) as stream:entries=list(stream)
        except OSError as err:
            errors.append(str(err));continue
        lower={x.name.casefold() for x in entries}
        groups={}
        for x in entries:
            if x.name.startswith(".") or x.is_symlink():continue
            p=folder/x.name
            if x.is_dir(follow_symlinks=False):stack.append(p)
            elif p.suffix.lower() in VIDEO:
                total+=1;groups.setdefault(p.stem.casefold(),[]).append(p)
        for stem, group in groups.items():
            if stem+".nfo" in lower:existing+=len(group)
            elif len(group)>1:conflicts+=len(group)
            else:candidates.extend(group)
    return candidates,total,existing,conflicts,errors
def scan_one(job, root, dictionary, apply):
    p,signature=job
    try:
        args=["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(p)]
        result=subprocess.run(args,capture_output=True,timeout=30)
        if result.returncode:raise ValueError("ffprobe could not read container")
        info=json.loads(result.stdout)
        rel=str(p.relative_to(root)); override=dictionary.get("overrides",{}).get(rel,{})
        if override.get("size")!=signature[0] or override.get("mtime_ns")!=signature[1]:override={}
        raw,d=xml_bytes(p,info,dictionary,override.get("fields"))
        st=p.stat()
        if [st.st_size,st.st_mtime_ns]!=signature:return "changed",None
        if apply:
            # Recheck case-insensitive sidecar for a concurrent writer.
            if p.with_suffix(".nfo").exists():return "existing",None
            try:exclusive_publish(p.with_suffix(".nfo"),raw)
            except FileExistsError:return "existing",None
        return "created" if apply else "preview",{"studio":bool(d["studio"]),"cast":bool(d["actors"]),"plot":bool(d["plot"])}
    except (OSError,ValueError,subprocess.SubprocessError,ET.ParseError) as e:
        return "error",type(e).__name__+": "+(str(e)[:160] if not isinstance(e,OSError) else str(e.errno))
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path);ap.add_argument("--mount",type=Path);ap.add_argument("--dictionary",type=Path,required=True);ap.add_argument("--state",type=Path,required=True)
    ap.add_argument("--write",action="store_true");ap.add_argument("--workers",type=int,default=3);ap.add_argument("--limit",type=int,default=0);ap.add_argument("--settle-seconds",type=int,default=120);ap.add_argument("--after-run",type=Path)
    a=ap.parse_args()
    root=a.root.resolve()
    if not root.is_dir() or (a.mount and (not os.path.ismount(a.mount) or not root.is_relative_to(a.mount.resolve()))):raise SystemExit("Expected media mount unavailable")
    a.state.parent.mkdir(parents=True,exist_ok=True)
    with open(a.state.with_suffix(".lock"),"a") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit("Metadata scan already running")
        prev=load(a.state,{})
        failures=prev.get("failures",{});dictionary=load(a.dictionary,{})
        files,total,existing,conflicts,walkerrors=inventory(root)
        now=time.time();jobs=[];deferred=0
        for p in sorted(files, key=lambda p:(str(p.relative_to(root)) not in dictionary.get("overrides",{}),str(p).casefold())):
            try:st=p.stat()
            except OSError:deferred+=1;continue
            sig=[st.st_size,st.st_mtime_ns];rel=str(p.relative_to(root));old=failures.get(rel,{})
            if not st.st_size or now-st.st_mtime<a.settle_seconds or (old.get("signature")==sig and old.get("retry_after",0)>now):deferred+=1;continue
            jobs.append((p,sig))
        if a.limit:jobs=jobs[:a.limit]
        failures={str(p.relative_to(root)):failures[str(p.relative_to(root))] for p in files if str(p.relative_to(root)) in failures}
        state=dict(started=now,updated=now,running=True,total=total,existing=existing,conflicts=conflicts,walk_errors=len(walkerrors),selected=len(jobs),deferred=deferred,done=0,created=0,preview=0,errors=0,studio=0,cast=0,plot=0,changed=0,failures=failures)
        save(a.state,state)
        # Bounded concurrency. Each invocation probes only missing files; errors back off.
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(4,a.workers))) as pool:
            for (p,sig),(result,detail) in zip(jobs,pool.map(lambda job:scan_one(job,root,dictionary,a.write),jobs)):
                rel=str(p.relative_to(root));state["done"]+=1
                if result=="error":
                    state["errors"]+=1;old=failures.get(rel,{});attempts=(old.get("attempts",0) if old.get("signature")==sig else 0)+1
                    failures[rel]={"signature":sig,"attempts":attempts,"reason":detail,"retry_after":time.time()+min(3600,60*2**min(attempts,6))}
                else:
                    failures.pop(rel,None);state[result]=state.get(result,0)+1
                    if detail:
                        for k in ("studio","cast","plot"):state[k]+=int(detail[k])
                if state["done"]%10==0:
                    state["updated"]=time.time();save(a.state,state)
        state.update(running=False,updated=time.time(),remaining=max(0,total-existing-state["created"]-conflicts))
        if state["created"] and a.after_run:
            try:state["refresh_exit"]=subprocess.run([str(a.after_run)],env={**os.environ,"VIDEO_CHANNEL_FOLDER":str(root)},timeout=30).returncode
            except (OSError,subprocess.TimeoutExpired):state["refresh_exit"]=1
        save(a.state,state)
        print(json.dumps({k:v for k,v in state.items() if k!="failures"}))
if __name__=="__main__":main()
