"""writes points to influxdb in batches: at 100 hz one http request per frame would be too many.
shared by the proxy and the desktop agent."""

from influxdb_client import InfluxDBClient, Point, WriteOptions


class InfluxSink:
    def __init__(self, url: str, token: str, org: str, bucket: str):
        self.client = InfluxDBClient(url=url, token=token, org=org)
        self.bucket = bucket
        # flush every 500 points or every second, whichever comes first
        self.api = self.client.write_api(write_options=WriteOptions(batch_size=500, flush_interval=1000))

    def write(self, points: list[Point]) -> None:
        self.api.write(bucket=self.bucket, record=points)

    def close(self) -> None:
        self.api.close()  # flushes what is left
        self.client.close()
