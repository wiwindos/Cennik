"""Browser regression fixture for the complete opportunity card."""
import argparse,socket,subprocess,sys,tempfile,threading,time
from pathlib import Path
import uvicorn
from cennik.workspace.web import create_app
from cennik.core.models import Run


def main():
    p=argparse.ArgumentParser()
    for key in ('node','playwright','browser'):p.add_argument('--'+key,required=True)
    p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
    from auction_fixture import approve_workspace
    from test_bulk import opportunity
    from test_opportunity_detail import seed_prices
    with tempfile.TemporaryDirectory(prefix='cennik-detail-ui-') as directory:
        app=create_app(Path(directory));w=app.state.workspace;approve_workspace(w)
        w.save_settings(w.settings().model_copy(update={k:False for k in ('auto_import','auto_recalculate','auto_refresh','auto_fyi','auto_references','auto_history','auto_disenchant_check')}))
        seed_prices(w)
        def publish(name,remove_selected=False):
            values=[]
            now=w.evaluation_now()
            for i in range(36):
                if remove_selected and i==0:continue
                o=opportunity(name+'-'+str(i),strategy='craft_disenchant',item=4239+i)
                o.run_id=name;o.item_name='Craft fixture '+str(i)
                r=dict(spell_id=100+i,result_item_id=o.item_id,name='Leather craft '+str(i),skill_required=175,
                       profession='Leatherworking',qty_min=1,qty_max=1)
                o.details.update(recipe=r,materials=[dict(item_id=2589,item_name='Linen Cloth',quantity=2,
                    source='auction',unit_price_copper=110,cost_copper=220)],
                    steps=[dict(recipe=r,batches=1,output_quantity=1,inputs=[dict(item_id=2589,quantity=2)])]*8)
                y=o.details['disenchant']['yields'][0];y.update(name='Strange Dust',unit_price_copper=80,liquidity={'conservative_sales_per_day':None})
                o.risk_flags=['liquidity_unknown','material_depth_unknown','profession_skill_recipe_access_unconfirmed']
                values.append(o)
            run=Run(run_id=name,market=w.market_key,started_at=now,as_of=now,generation=w.generation(),
                    config=w.store.settings().config,strategy_versions={},status='completed')
            w.store.begin(run,name);w.store.finish(run,values)
        publish('first')
        @app.post('/fixture/rehome')
        def rehome():
            w.submit('fixture_publication',lambda:publish('second'));w.future.result(10)
            return {'ok':True}
        @app.post('/fixture/remove-selected')
        def remove_selected():
            w.submit('fixture_publication',lambda:publish('third',True));w.future.result(10)
            return {'ok':True}
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='warning'))
        t=threading.Thread(target=server.run);t.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.05)
            subprocess.run([a.node,str(Path(__file__).with_suffix('.cjs')),a.playwright,a.browser,str(a.output.resolve()),f'http://127.0.0.1:{port}'],check=True,timeout=120)
        finally:server.should_exit=True;t.join(20);w.close()

if __name__=='__main__':main()
