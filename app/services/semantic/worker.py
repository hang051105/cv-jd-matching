"""Private socket worker: CV/JD inputs/vectors stay in memory only."""
from app.services.process_guard import bind_parent_lifetime
bind_parent_lifetime()

import os
import socket
from .isolated import read_message,send_message
from .sentence_transformer_provider import SentenceTransformerProvider


def main():
    channel=socket.socket(fileno=int(os.environ['CVJD_SEMANTIC_FD']))
    provider=None
    try:
        while True:
            value=read_message(channel)
            if provider is None:provider=SentenceTransformerProvider(**value['config'])
            method=value['method']
            if method not in ('compare','rank_many','warm_texts'):raise ValueError('Unknown operation')
            kwargs=value['kwargs']
            if 'cache_key' in kwargs:
                # Production callers use tuple keys. Preserve cache signature.
                kwargs['cache_key']=tuple(kwargs['cache_key'])
            result=getattr(provider,method)(*value['args'],**kwargs)
            send_message(channel,{'result':result,'revision':provider.model_revision,'health':provider.health_snapshot()})
    except (OSError,ValueError):
        pass
    finally:
        channel.close()


if __name__=='__main__':main()
