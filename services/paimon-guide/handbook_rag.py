"""Local, versioned handbook retrieval. A short handbook entry is one indivisible passage."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Lock

from knowledge import Knowledge, normalize, terms, QUERY_FILLER


ROOT = Path(__file__).resolve().parents[2]
MODES = ("lexical", "dense", "hybrid", "rerank")
DIM = 512
MODELS = {
    "model": ("Xenova/bge-small-zh-v1.5",
              "15b717c382bcb518ba457b93ea6850ede7f4f1cd8937454aa06972366cd19bcc",
              "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
    "reranker": ("Xenova/bge-reranker-base",
                 "dd98f3e67837d23210a6b7550c08cced4f61845b940ac45be3565840a10f3244",
                 "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c"),
}


def resources():
    return Path(os.environ.get("PAIMON_RAG_DIR") or ROOT / ".tools/paimon-rag")


def download(root):
    """Opt-in download only. Pin bytes even when the upstream branch moves."""
    for folder, (repo, model_hash, tokenizer_hash) in MODELS.items():
        (root / folder).mkdir(parents=True, exist_ok=True)
        for remote, expected in (("onnx/model_quantized.onnx", model_hash), ("tokenizer.json", tokenizer_hash)):
            dest = root / folder / Path(remote).name
            if dest.is_file() and digest(dest) == expected:
                continue
            temp = dest.with_suffix(dest.suffix + f".{os.getpid()}.part")
            try:
                subprocess.run(["curl", "--fail", "--location", "--retry", "2", "--proto", "=https",
                                f"https://huggingface.co/{repo}/resolve/main/{remote}", "-o", str(temp)], check=True)
                if digest(temp) != expected:
                    raise ValueError(f"Unexpected SHA256 for {repo}/{remote}")
                temp.replace(dest)
            finally:
                temp.unlink(missing_ok=True)


def dependencies(root):
    for folder in (root / "python", ROOT / ".tools/paimon-chatgpt"):
        if folder.is_dir() and str(folder) not in sys.path:
            sys.path.append(str(folder))


def digest(path):
    h = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


class Encoder:
    def __init__(self, root, name):
        folder = root / name
        model, tokenizer = folder / "model_quantized.onnx", folder / "tokenizer.json"
        if not model.is_file() or not tokenizer.is_file() or (digest(model), digest(tokenizer)) != MODELS[name][1:]:
            raise ValueError(name + "_missing_or_changed")
        import onnxruntime as ort
        from tokenizers import Tokenizer
        opts = ort.SessionOptions()
        opts.intra_op_num_threads, opts.inter_op_num_threads = 3, 1
        self.session = ort.InferenceSession(str(model), sess_options=opts, providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(str(tokenizer))
        self.tokenizer.enable_truncation(max_length=384)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id("[PAD]" if name == "model" else "<pad>"))

    def run(self, inputs):
        import numpy as np
        batch = self.tokenizer.encode_batch(inputs)
        fields = {"input_ids": "ids", "attention_mask": "attention_mask", "token_type_ids": "type_ids"}
        feed = {node.name: np.asarray([getattr(row, fields[node.name]) for row in batch], dtype=np.int64)
                for node in self.session.get_inputs()}
        output = self.session.run(None, feed)[0]
        if not np.isfinite(output).all():
            raise ValueError("nonfinite_output")
        if output.ndim == 2:
            return output[:, 0].tolist()
        cls = output[:, 0, :]
        return (cls / np.linalg.norm(cls, axis=1, keepdims=True)).astype("<f4")


def passage(doc):
    return doc["title"] + "。" + doc["path"] + "。" + doc["text"]


def metadata(k):
    return {"format": "entry-cls-l2-v1", "content_rev": k.revision, "mod_version": k.mod_version,
            "model": list(MODELS["model"]), "dimension": DIM, "ids": sorted(k.documents)}


def connect(path, create=False):
    import sqlite_vec
    db = sqlite3.connect(path.resolve().as_uri() + ("?mode=rwc" if create else "?mode=ro"), uri=True,
                         check_same_thread=False)
    try:
        db.enable_load_extension(True)
        sqlite_vec.load(db)
        db.enable_load_extension(False)
        return db
    except Exception:
        db.close()
        raise


def build_index(knowledge, root=None):
    root = Path(root or resources())
    dependencies(root)
    encoder = Encoder(root, "model")
    spec = metadata(knowledge)
    dest = root / "handbook.sqlite3"
    temp = dest.with_suffix(f".{os.getpid()}.tmp")
    db = connect(temp, create=True)
    try:
        with db:
            db.execute("CREATE TABLE manifest (data TEXT NOT NULL)")
            db.execute("INSERT INTO manifest VALUES (?)", (json.dumps(spec, sort_keys=True),))
            db.execute(f"CREATE VIRTUAL TABLE passages USING vec0(embedding float[{DIM}])")
            for start in range(0, len(spec["ids"]), 8):
                inputs = [passage(knowledge.documents[key]) for key in spec["ids"][start:start+8]]
                for row, vector in enumerate(encoder.run(inputs), start + 1):
                    db.execute("INSERT INTO passages(rowid,embedding) VALUES (?,?)", (row, vector.tobytes()))
    finally:
        db.close()
    temp.replace(dest)
    return dest


class Retriever:
    def __init__(self, knowledge, root=None):
        self.knowledge = knowledge
        self.root = Path(root or resources())
        dependencies(self.root)
        self.lock = Lock()
        self.db = self.encoder = self.reranker = None
        self.errors = []
        self.ids = sorted(knowledge.documents)
        self.names = {}
        for key, doc in knowledge.documents.items():
            self.names.setdefault(normalize(doc["title"]), set()).add(key)
        for target in knowledge.query_targets.values():
            if target["kind"] in ("guide", "summon") and target.get("source") in knowledge.documents:
                for name in target["aliases"]:
                    self.names.setdefault(normalize(name), set()).add(target["source"])
        try:
            self.db = connect(self.root / "handbook.sqlite3")
            manifest = json.loads(self.db.execute("SELECT data FROM manifest").fetchone()[0])
            ids = sorted(row[0] for row in self.db.execute("SELECT rowid FROM passages"))
            if manifest != metadata(knowledge) or ids != list(range(1, len(self.ids)+1)):
                raise ValueError("stale_index")
            self.encoder = Encoder(self.root, "model")
        except Exception as exc:
            self.errors.append("dense:" + str(exc))
            self.close()
        if self.encoder:
            try:
                self.reranker = Encoder(self.root, "reranker")
            except Exception as exc:
                self.errors.append("rerank:" + str(exc))

    def close(self):
        if self.db:
            self.db.close()
            self.db = self.encoder = self.reranker = None

    def exact(self, question):
        text = normalize(question)
        matches = [name for name in self.names if len(name) >= 2 and name in text]
        # Suppress shorter overlapping names, but keep independently named entities.
        result = set()
        for name in sorted(matches, key=len, reverse=True):
            if name in text:
                result.update(self.names[name])
                text = text.replace(name, " ")
        return result

    def dense(self, question):
        vector = self.encoder.run(["为这个句子生成表示以用于检索相关文章：" + question])[0]
        rows = self.db.execute("SELECT rowid,distance FROM passages WHERE embedding MATCH ? AND k=? ORDER BY distance",
                               (vector.tobytes(), len(self.ids)))
        return {self.ids[row-1]: 1 - distance**2 / 2 for row, distance in rows}

    def search(self, question, mode="rerank", limit=5):
        if mode not in MODES or not isinstance(question, str) or not 1 <= limit <= len(self.ids):
            raise ValueError("invalid_search")
        question = question.strip()
        if not question:
            return []
        with self.lock:
            return self._search(question, mode, limit)

    def _search(self, question, mode, limit):
        docs = self.knowledge.documents
        exact = self.exact(question)
        lex = [row["id"] for row in self.knowledge.search(question, limit=len(docs))]
        cos = {}
        if mode != "lexical" and self.encoder:
            try:
                cos = self.dense(question)
            except Exception as exc:
                self.errors.append("dense:" + str(exc))
                self.close()
        used = mode if cos else "lexical"
        ranks = [{key: rank for rank, key in enumerate(keys, 1)} for keys in (lex, cos)]
        scores = {key: sum(1 / (30 + r[key]) for r in ranks if key in r)
                  for key in set(lex) | set(cos)}
        cross = {}
        if used == "lexical":
            order = lex
        elif used == "dense":
            order = list(cos)
        else:
            order = sorted(scores, key=lambda key: (key not in exact, -scores[key], key))
            if mode == "rerank":
                candidates = list(dict.fromkeys(order[:6] + list(cos)[:3] + lex[:3]))
                if self.reranker:
                    try:
                        pairs = [(question, passage(docs[key])) for key in candidates]
                        cross = dict(zip(candidates, self.reranker.run(pairs)))
                    except Exception as exc:
                        self.errors.append("rerank:" + str(exc))
                        self.reranker = None
                if cross:
                    order = sorted(cross, key=lambda key: (key not in exact, -cross[key], -scores[key], key)) + [
                        key for key in order if key not in cross]
                else:
                    used = "hybrid"
        return [{**docs[key], "source_id": key, "content_rev": self.knowledge.revision, "rank": index,
                 "mode": used, "exact": key in exact, "lexical_rank": ranks[0].get(key),
                 "dense_rank": ranks[1].get(key), "cosine": cos.get(key), "rrf": scores[key],
                 "cross": cross.get(key)} for index, key in enumerate(order[:limit], 1)]


def supported(question, hits):
    """Screen weak retrieval. The reader must still check the requested attribute."""
    for hit in hits:
        if hit["exact"]:
            return True
        if hit["cross"] is not None and hit["cross"] >= -3 and hit["cosine"] >= .42:
            return True
        overlap = (set(terms(question)) - QUERY_FILLER) & set(terms(hit["title"] + " " + hit["text"]))
        if len(overlap) >= 2 and (hit["cosine"] is None or hit["cosine"] >= .55):
            return True
    return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--question")
    parser.add_argument("--mode", choices=MODES, default="rerank")
    args = parser.parse_args()
    if args.download:
        download(resources())
    kb = Knowledge()
    if args.build:
        print(build_index(kb))
    if args.question:
        searcher = Retriever(kb)
        print(json.dumps({"errors": searcher.errors, "hits": searcher.search(args.question, args.mode)}, ensure_ascii=False))
        searcher.close()
    kb.connection.close()
