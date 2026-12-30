"""Локальный разбор JSON из Telegram Desktop. Только личные диалоги. Python 3.10+."""
import argparse, datetime, json, os, re, sqlite3, sys
from pathlib import Path
from contextlib import closing

def fields(path):
    import ijson
    # В общем экспорте чат находится в chats.list, в одиночном он сам корневой объект.
    with path.open('rb') as f:
        for p,event,val in ijson.parse(f):
            if p=='personal_information.user_id' and val:
                yield 'account',str(val)
            if p.startswith('chats.list.item.'):
                p=p[16:]
            if p in ('name','type','id') and event in ('string','number'):
                yield p,val
            if p=='messages' and event=='start_array':
                yield 'begin',None
            if p=='messages.item' and event=='start_map':
                row={'parts':[]}
            if p in ('messages.item.id','messages.item.type','messages.item.date','messages.item.date_unixtime','messages.item.from_id') and event in ('string','number'):
                row[p.split('.')[-1]]=val
            if p in ('messages.item.text','messages.item.text.item','messages.item.text.item.text') and event=='string':
                row['parts'].append(val)
            if p=='messages.item' and event=='end_map':
                yield 'message',row
            if p=='messages' and event=='end_array':
                yield 'end',None

def digits(x):
    return str(x or '').removeprefix('user')

def load(c,a):
    me=a.me
    allowed=set(getattr(a,'ids',None) or [])
    selected=set()
    count=0
    for path in a.files:
        chat={};active=False
        for key,v in fields(path):
            if key=='account':
                if me and me!=v:sys.exit('Выгрузки разных аккаунтов. Используй разные папки.')
                me=v
            elif key in ('id','type','name'):chat[key]=v
            elif key=='begin':
                cid=str(chat.get('id',''))
                active=chat.get('type')=='personal_chat' and cid.isdigit() and cid!=me
                if not active:continue
                count+=1
                name=str(chat.get('name') or 'Без имени')
                if a.cmd=='list':
                    print(cid,json.dumps(name,ensure_ascii=False))
                    continue
                active=a.all_personal or cid in allowed
                if not active:continue
                if not me or not me.isdigit():sys.exit('Для отдельного чата укажи числовой ID своего аккаунта через --me.')
                if cid==me:sys.exit('Проверь ID своего аккаунта.')
                c.execute('insert or ignore into owner values (?)',(me,))
                if c.execute('select count(*) from owner').fetchone()[0]!=1:sys.exit('Создай отдельную базу для другого аккаунта.')
                c.execute('insert or replace into people values (?,?)',(cid,name))
                selected.add(cid)
            elif key=='end':chat={};active=False
            elif key=='message' and active and a.cmd=='import':
                text=''.join(v['parts'])
                if v.get('type')!='message' or not text.strip():continue
                sender=digits(v.get('from_id'))
                side=1 if sender==me else (0 if sender==cid else None)
                ts=v.get('date_unixtime')
                date=datetime.datetime.fromtimestamp(int(ts),datetime.timezone.utc).isoformat() if ts else v.get('date','')
                c.execute('insert into messages values(?,?,?,?,?) on conflict(chat,id) do update set stamp=excluded.stamp,own=excluded.own,body=excluded.body',(cid,int(v['id']),date,side,text))
    if not count:sys.exit('Личные диалоги не найдены. Проверь формат JSON Telegram Desktop.')
    if a.cmd=='list':return
    if allowed-selected:sys.exit('Не все выбранные чаты найдены. Импорт отменён. Проверь список ID.')
    if not selected:sys.exit('Не выбрано ни одного доступного диалога.')
    c.commit()
    print('Обработано диалогов',len(selected),'· текстов в базе',c.execute('select count(*) from messages').fetchone()[0])

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=Path('private/telegram.sqlite'))
    sub=parser.add_subparsers(dest='cmd',required=True)
    for act in ('list','import'):
        p=sub.add_parser(act);p.add_argument('files',type=Path,nargs='+');p.add_argument('--me',help='ID владельца для одиночной выгрузки')
        if act=='import':
            group=p.add_mutually_exclusive_group(required=True)
            group.add_argument('--ids',nargs='+')
            group.add_argument('--all-personal',action='store_true',help='Вся личная переписка. Включает частные сообщения.')
    p=sub.add_parser('search');p.add_argument('words',nargs='+');p.add_argument('--limit',type=int,default=30)
    p.add_argument('--incoming',action='store_true');p.add_argument('--snippets',action='store_true')
    p=sub.add_parser('prepare');p.add_argument('--ids',nargs='+',required=True);p.add_argument('--out',type=Path,required=True)
    a=parser.parse_args()
    if a.cmd=='list':return load(None,a)
    if a.cmd!='import' and not a.db.exists():sys.exit('Сначала выполни import.')
    a.db.parent.mkdir(parents=True,exist_ok=True)
    if a.db.is_symlink():sys.exit('Выбери обычный файл в личной папке.')
    with closing(sqlite3.connect(a.db)) as c:
        if a.cmd=='import':
            c.executescript('''create table if not exists owner(id text primary key);
            create table if not exists people(chat text primary key, name text);
            create table if not exists messages(chat text,id integer,stamp text,own integer,body text,primary key(chat,id));''')
            load(c,a);return
        if a.cmd=='search':
            if not 0<a.limit<=1000 or not all(v.strip() for v in a.words):sys.exit('Укажи слова и лимит 1–1000.')
            terms=[v.casefold().replace('ё','е') for v in a.words]
            sql='select chat,id,stamp,own,body from messages'+(' where own=0' if a.incoming else '')+' order by stamp desc'
            n=0
            for cid,mid,stamp,side,text in c.execute(sql):
                value=text.casefold().replace('ё','е')
                pos=min((value.find(w) for w in terms if w in value),default=-1)
                if pos<0:continue
                row={'chat':cid,'message':mid,'date':stamp,'out':side}
                if a.snippets:row['fragment']=text[max(0,pos-85):pos+120]
                print(json.dumps(row,ensure_ascii=False));n+=1
                if n==a.limit:break
            print('Показано совпадений',n,file=sys.stderr)
            return
        names=dict(c.execute('select chat,name from people'))
        if not all(i.isdigit() and i in names for i in a.ids):sys.exit('Проверь ID диалогов.')
        if a.out.exists():sys.exit('Выбери новую папку. Исходные данные не изменены.')
        a.out.mkdir(parents=True)
        people={};skipped=0
        for cid in set(a.ids):
            people[cid]={'name':names[cid]}
            with (a.out/(cid+'.jsonl')).open('x',encoding='utf-8') as f:
                for mid,stamp,side,body in c.execute('select id,stamp,own,body from messages where chat=? order by id',(cid,)):
                    if side is None or not stamp.endswith(('+00:00','Z')):
                        skipped+=1;continue
                    f.write(json.dumps({'id':mid,'d':stamp[:16].replace('T',' '),'ya' if side else 'on':1,'t':body},ensure_ascii=False)+'\n')
        (a.out/'names.json').write_text(json.dumps(people,ensure_ascii=False),encoding='utf-8')
        print('Подготовлено диалогов',len(people),'· пропущено без автора или времени UTC',skipped)
if __name__=='__main__':
    main()
