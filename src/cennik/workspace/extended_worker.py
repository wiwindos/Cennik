"""Disposable analysis process. Reads an immutable input, never the live database."""
import argparse
import gc
import json
import os
import time
from datetime import datetime
from pathlib import Path

from ahledger.util import atomic_json
from cennik.core.interfaces import EvaluationContext
from cennik.core.models import Item, PriceObservation, Recipe, Run
from cennik.core.ranking import rank_candidates
from cennik.engines.disenchant import DisenchantRules
from cennik.engines.prices import PriceEngine
from cennik.strategies import default_registry


class SnapshotProvider:
    def __init__(self,data):
        self.market=data['market'];self.as_of=datetime.fromisoformat(data['as_of'])
        self.source_quality=data.pop('quality')
        self.prices={int(k):PriceObservation.model_validate(v) for k,v in data.pop('prices').items()}
        self.catalog={int(k):Item.model_validate(v) for k,v in data.pop('items').items()}
        self.recipe_rows=[Recipe.model_validate(v) for v in data.pop('recipes')]
        self.history={int(k):[PriceObservation.model_validate(v) for v in rows]
            for k,rows in data.pop('sales_history').items()}
    def current_prices(self):return self.prices
    def items(self):return self.catalog
    def recipes(self):return self.recipe_rows
    def quality(self):return self.source_quality
    def sales_history(self,days):
        return self.history
    def historical_prices(self,days):return {}
    def source_reference(self,item_id):return None

def calculate(snapshot,output,progress,token=None):
    data=json.loads(snapshot.read_text('utf-8'));run=Run.model_validate(data.pop('run'))
    provider=SnapshotProvider(data);prices=PriceEngine(provider,run.config)
    context=EvaluationContext(provider,run.config,run.run_id,run.started_at,prices,provider.items(),
        disenchant=DisenchantRules.model_validate(data.pop('rules')),selection=data.pop('selection'),
        disenchant_metadata=data.pop('rules_metadata',None))
    gc.collect()
    unique={};registry=default_registry();started=time.monotonic()
    for n,strategy in enumerate(registry.selected(data['strategies'])):
        atomic_json(progress,{'pid':os.getpid(),'token':token,'strategy':strategy.id,'completed':n,'total':len(data['strategies']),
            'elapsed_seconds':round(time.monotonic()-started,1)})
        values=strategy.evaluate(context)
        rank_candidates(values,strategy,context,unique,run)
        del values
    atomic_json(output,{'items':[v.model_dump(mode='json') for v in unique.values()],
        'rejections':context.diagnostics,'elapsed_seconds':round(time.monotonic()-started,1)})

def main():
    p=argparse.ArgumentParser();p.add_argument('--snapshot',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--progress',type=Path,required=True)
    p.add_argument('--ready',type=Path)
    p.add_argument('--token')
    a=p.parse_args()
    atomic_json(a.progress,{'pid':os.getpid(),'token':a.token,'stage':'loading_snapshot'})
    try:
        if a.ready:
            deadline=time.monotonic()+5
            while True:
                try:ack=json.loads(a.ready.read_text('utf-8'))
                except (OSError,ValueError):ack={}
                if ack.get('token')==a.token:break
                if time.monotonic()>=deadline:raise RuntimeError('Контроллер не подтвердил запуск процесса')
                time.sleep(.01)
        calculate(a.snapshot,a.output,a.progress,a.token)
    except Exception as error:
        atomic_json(a.progress,{'error':type(error).__name__,'message':str(error)[:300]})
        raise

if __name__=='__main__':main()
# EOF
