"""Small, market-scoped comparison quotes for the open opportunity card."""


def item_context(workspace, ids):
    ids = sorted({int(i) for i in ids})
    if not ids or len(ids)>150 or min(ids)<=0 or max(ids)>2147483647:
        raise ValueError('Нужно от 1 до 150 положительных ID предметов')
    cutoff=workspace.evaluation_now()
    own_only=workspace.settings().own_data_only
    rows=workspace.market.rows('''SELECT item_id,source,observed_at,min_copper,median_copper,median30d_copper
        FROM price_snapshots WHERE market=? AND item_id IN (SELECT unnest(?)) AND observed_at<=?
        QUALIFY row_number() OVER(PARTITION BY item_id,source ORDER BY observed_at DESC,retrieved_at DESC)=1''',
        [workspace.market_key,ids,cutoff])
    result={i:{'item_id':i,'current':None,'history':None} for i in ids}
    for row in rows:
        if own_only and row['source']=='AHL1':continue
        entry=result[row['item_id']]
        if row['min_copper'] and (entry['current'] is None or row['observed_at']>entry['current']['observed_at']):
            entry['current']={k:row[k] for k in ('source','observed_at','min_copper','median_copper')}
        if row['source']=='AHL1' and row['median30d_copper'] and row['median30d_copper']>0:
            entry['history']={'copper':row['median30d_copper'],'period_days':30,'source':'AHledger',
                              'observed_at':row['observed_at'],'basis':'ahl_median30d'}
    return {'items':list(result.values()),'as_of':cutoff,'own_data_only':own_only}
