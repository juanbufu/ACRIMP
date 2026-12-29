"""Read selected column chunks of anonymous AWS Ethereum date partitions serially."""
import json
import struct
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / "work/ens-source-check/s3-chunks"
CACHE.mkdir(exist_ok=True)
sys.path.insert(0, str(ROOT / "work/real-access/aml-long/lib"))
import pyarrow.parquet as pq

BASE = "https://aws-public-blockchain.s3.us-east-2.amazonaws.com/"


def get(url, interval=None):
    headers = {} if interval is None else {"Range": "bytes=%d-%d" % interval}
    # A different cache key per byte range also works through intermediary proxies.
    if interval:
        url += "?part_offset=%d" % interval[0]
    for attempt in range(3):
        time.sleep(.35)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as f:
                if interval and (f.status != 206 or not f.headers["Content-Range"].startswith("bytes %d-%d/" % interval)):
                    raise ValueError("S3 did not honor the exact byte range")
                data = f.read()
                if interval and len(data) != interval[1] - interval[0] + 1:
                    raise ValueError("short S3 response")
                return data
        except urllib.error.HTTPError as err:
            if err.code not in (429, 502, 503, 504) or attempt == 2:
                raise
            time.sleep(max(int(err.headers.get("Retry-After", 0)), 60*2**attempt))


def objects(table):
    listing = CACHE / (table + ".json")
    if not listing.exists():
        rows = {}
        for month in ("08", "09"):
            prefix = f"v1.0/eth/{table}/date=2023-{month}-"
            xml = ET.fromstring(get(BASE + "?list-type=2&prefix=" + prefix))
            assert xml.findtext("{*}IsTruncated") == "false"
            for item in xml.findall("{*}Contents"):
                key = item.findtext("{*}Key")
                date = key.split("date=")[1].split("/")[0]
                if "2023-08-28" <= date <= "2023-09-04" and key.endswith(".parquet"):
                    if date in rows:
                        raise ValueError("multiple objects for date")
                    rows[date] = key, int(item.findtext("{*}Size"))
        assert len(rows) == 8
        listing.write_text(json.dumps(rows, indent=1))
    return json.loads(listing.read_text())


class Partition:
    def __init__(self, table, date):
        self.key, self.size = objects(table)[date]
        self.url = BASE + self.key
        self.path = CACHE / f"{date}.{table}.parquet"
        self.done = self.path.with_suffix(".ranges")
        self.ranges = set(self.done.read_text().splitlines()) if self.done.exists() else set()
        if not self.path.exists():
            trailer = get(self.url, (self.size - 8, self.size - 1))
            assert trailer[-4:] == b"PAR1"
            length = struct.unpack("<I", trailer[:4])[0]
            assert 0 < length < 20_000_000
            offset = self.size - 8 - length
            footer = get(self.url, (offset, self.size - 9))
            with self.path.with_suffix(".tmp").open("wb") as f:
                f.write(b"PAR1")
                f.seek(offset)
                f.write(footer + trailer)
            self.path.with_suffix(".tmp").replace(self.path)
        self.parquet = pq.ParquetFile(self.path)
        self.meta = self.parquet.metadata

    def col(self, group, name):
        for n in range(group.num_columns):
            col = group.column(n)
            if col.path_in_schema.split(".")[0] == name:
                return col
        raise ValueError("Unknown column " + name)

    def read(self, index, names):
        group = self.meta.row_group(index)
        for name in names:
            col = self.col(group, name)
            lo = col.dictionary_page_offset if col.has_dictionary_page else col.data_page_offset
            hi = lo + col.total_compressed_size - 1
            token = f"{lo}-{hi}"
            if token not in self.ranges:
                data = get(self.url, (lo, hi))
                with self.path.open("r+b") as f:
                    f.seek(lo)
                    f.write(data)
                with self.done.open("a") as f:
                    print(token, file=f)
                self.ranges.add(token)
        return self.parquet.read_row_group(index,columns=names,use_threads=False)

    def groups(self, lo, hi, block_col="block_number"):
        for index in range(self.meta.num_row_groups):
            st = self.col(self.meta.row_group(index), block_col).statistics
            if st is None or not st.has_min_max or not (st.max < lo or hi < st.min):
                yield index


if __name__ == "__main__":
    for table in ("traces","transactions","logs","blocks"):
        p = Partition(table, "2023-08-30")
        print(table,p.meta.num_row_groups,p.meta.num_rows,p.parquet.schema_arrow.names,flush=True)
        for col_index in range(p.meta.row_group(0).num_columns):
            c=p.meta.row_group(0).column(col_index)
            print(c.path_in_schema,c.total_compressed_size,str(c.statistics)[:160])
