"""Compare four retrieval methods on the same source-labelled questions, without a generator."""
import argparse
import json
from pathlib import Path
from time import perf_counter

from handbook_rag import MODES, Retriever, supported
from knowledge import Knowledge


CASES = [
    ("普通巨鹿在什么季节来袭？", "boss/deerclops"),
    ("晶体独眼巨鹿的附身有什么前提？", "boss/mutateddeerclops"),
    ("装甲熊獾要留意哪些攻击？", "boss/mutatedbearger"),
    ("附身座狼召来的狗怎么应付？", "boss/mutatedwarg"),
    ("没带贡品能不能把蜂后引出来？", "boss/beequeen"),
    ("哪只怪收了烫手的暖石就会翻脸？", "boss/antlion"),
    ("被柱子捆住的猪，要怎样才能让它挣脱？", "boss/daywalker"),
    ("岩浆池常驻的家伙被杀后多久再刷？", "boss/dragonfly"),
    ("三个台子是什么阵形才能引来风暴？", "lunar/triangle"),
    ("海底沉下去的贡品拿什么捞？", "lunar/tribute"),
    ("隐士搬家之前两张地图分别给谁？", "lunar/relocate"),
    ("为了让中央构造体出现，海面要铺几格？", "lunar/floor"),
    ("瓦格斯塔夫离开遗留物了，怎么交启迪碎片？", "lunar/rift"),
    ("门边三处祭品圈要放一样的器官吗？", "shadow/queen"),
    ("修复大门得给第一只手几块石头？", "shadow/repair"),
    ("要从哪种生物留下的洞钻到中庭？", "shadow/gate"),
    ("暗影编织者的召唤材料是什么？", "shadow/weaver"),
    ("交了证物时包满了，东西还能取回来吗？", "chapter/lumine_paimon"),
    ("为什么飞起来之后能量不再自己增加？", "chapter/lumine_energy"),
    ("飞过海面比在陆地上更耗能吗？", "chapter/lumine_wing"),
    ("小屋里照料庄稼的帮手冬天去哪了？", "chapter/lumine_aranara"),
    ("觉醒的七天神像能提高多少生命上限？", "chapter/lumine_statue"),
    ("装备哪个容器才能从战斗掉落里发现圣遗物？", "chapter/lumine_relic"),
    ("谁的遗珍可以把材料换成另一种资源？", "chapter/relic_wilson"),
]


def evaluate(retriever, cases=CASES):
    rows, metrics = [], {}
    for question, expected in cases:
        if expected not in retriever.knowledge.documents:
            raise ValueError(expected)
        results = {}
        for mode in MODES:
            start = perf_counter()
            hits = retriever.search(question, mode, len(retriever.ids))
            if hits and hits[0]["mode"] != mode:
                raise RuntimeError(f"{mode} unavailable: {retriever.errors}")
            rank = next((hit["rank"] for hit in hits if hit["id"] == expected), None)
            results[mode] = {"rank": rank, "ms": round(1000 * (perf_counter() - start), 2),
                             "top5": [hit["id"] for hit in hits[:5]]}
        rows.append({"question": question, "expected": expected, "results": results,
                     "passes_evidence_gate": supported(question, hits[:5])})
    for mode in MODES:
        ranks = [r["results"][mode]["rank"] for r in rows]
        metrics[mode] = {"recall@5": sum(bool(r and r <= 5) for r in ranks) / len(rows),
                         "mrr": sum(1 / r if r else 0 for r in ranks) / len(rows),
                         "top1": ranks.count(1), "mean_ms": round(sum(
                             row["results"][mode]["ms"] for row in rows) / len(rows), 1)}
    return {"content_rev": retriever.knowledge.revision, "count": len(rows), "metrics": metrics, "rows": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, help="JSON list of [question, source_id] pairs")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    knowledge = Knowledge()
    searcher = Retriever(knowledge)
    try:
        result = evaluate(searcher, json.loads(args.cases.read_text(encoding="utf-8")) if args.cases else CASES)
        if args.output:
            args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(result["metrics"], indent=2))
    finally:
        searcher.close()
        knowledge.connection.close()
