"""Read-only discovery layer."""

from gpu_node_bootstrap.discovery.collector import collect_discovery
from gpu_node_bootstrap.discovery.gpu import GPU_QUERY_FIELDS, probe_gpus
from gpu_node_bootstrap.discovery.software import probe_software
from gpu_node_bootstrap.discovery.system import probe_system

__all__ = [
    "GPU_QUERY_FIELDS",
    "collect_discovery",
    "probe_gpus",
    "probe_software",
    "probe_system",
]
