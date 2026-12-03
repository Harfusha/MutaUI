import time

from mutaui.services.monitoring import HistoryStore


def test_remote_history_does_not_mix_servers_and_exports_csv(tmp_path):
    store = HistoryStore(tmp_path / "metrics.sqlite3")
    now = time.time()
    data = dict(
        cpu=13,
        mem_used=250,
        mem_total=1000,
        agent_cpu=None,
        agent_mem=50,
        agent_count=1,
        net_rx_rate=None,
        net_tx_rate=None,
        agent_read_rate=10,
        agent_write_rate=30,
    )
    store.add_remote("deploy@server:22", now - 5, data)
    store.add_remote("bob@another:22", now - 5, {**data, "cpu": 88})
    rows = store.query_remote("deploy@server:22", hours=0.5, now=now)
    assert len(rows) == 1 and rows[0]["cpu"] == 13
    assert rows[0]["agent_cpu"] is None
    path = tmp_path / "remote.csv"
    store.export_remote(path, "deploy@server:22")
    output = path.read_text(encoding="utf-8-sig")
    assert "deploy@server:22" in output
    assert "bob@another:22" not in output
    store.close()


def test_remote_chart_buckets_keep_metric_gaps(tmp_path):
    store = HistoryStore(tmp_path / "remote-gaps.sqlite3")
    now = time.time()
    base = dict(
        cpu=13,
        mem_used=250,
        mem_total=1000,
        agent_cpu=10,
        agent_mem=50,
        agent_count=1,
        net_rx_rate=2,
        net_tx_rate=3,
        agent_read_rate=4,
        agent_write_rate=5,
    )
    store.add_remote("deploy@server:22", now - 2, base)
    store.add_remote("deploy@server:22", now - 1, {**base, "cpu": None, "mem_used": 350})

    rows = store.query_remote("deploy@server:22", hours=0.5, now=now)

    assert len(rows) == 1
    assert rows[0]["cpu"] is None
    assert rows[0]["mem_used"] == 300
    store.close()
