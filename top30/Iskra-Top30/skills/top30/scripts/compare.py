"""Сверка 2–6 проверенных копий шаблона «Топ-30» на компьютере."""
import argparse, json, os, re, unicodedata, zipfile
from pathlib import Path
from openpyxl import load_workbook
from openpyxl.xml import DEFUSEDXML

levels=['Уже работаем','Обсуждаем задачи','Есть контакт']
def key(v):
    return ' '.join(unicodedata.normalize('NFKC',v).casefold().replace('ё','е').replace('«','').replace('»','').replace('"','').split())
def read(path,num):
    if path.suffix.casefold()!='.xlsx' or path.stat().st_size>4_000_000:
        raise ValueError('Нужны небольшие XLSX из шаблона.')
    with zipfile.ZipFile(path) as f:
        if sum(z.file_size for z in f.infolist())>16_000_000 or any(
            x.startswith(('xl/externalLinks','xl/embeddings','xl/vba','xl/media','xl/drawings','xl/comments')) for x in f.namelist()):
            raise ValueError('Оставь только две таблицы со значениями.')
    book=load_workbook(path,data_only=False,keep_links=False)
    if set(book.sheetnames)!={'Цели','Мои выходы'}:
        raise ValueError('Ожидаются два листа из шаблона.')
    result=[]
    for name,width in [('Цели',6),('Мои выходы',5)]:
        sheet=book[name]
        if (sheet.max_row>51 or sheet.max_column>width or sheet.sheet_state!='visible'
            or any(v.hidden for d in [sheet.column_dimensions,sheet.row_dimensions] for v in d.values())
            or sheet['B1'].value!='Компания или группа' or (width==5 and sheet['D1'].value!='Уровень связи')):
            raise ValueError('Проверь заголовки, скрытые данные и размер таблицы.')
        rows=[]
        for i,row in enumerate(sheet.iter_rows(min_row=1,max_col=width),1):
            for c in row:
                if c.data_type=='f' or c.comment or c.hyperlink or re.search(r'@|(?:t\.me|https?:)/|(?:\d[\s()+-]*){9,}',str(c.value or ''),re.I):
                    raise ValueError(f'Проверь файл {num}, лист «{name}», строку {i}. Убери ссылки, контакты, комментарии и формулы.')
            if i==1 or all(not c.value for c in row[1:]):continue
            val=key(str(row[1].value or ''))
            if not val:raise ValueError(f'Файл {num}, лист «{name}», строка {i}. Заполни компанию или группу.')
            level=str(row[3].value or '').strip()
            if width==5 and level not in levels:
                raise ValueError(f'Файл {num}, строка {i}. Укажи уровень из списка на листе «Мои выходы».')
            rows.append((val,i,levels.index(level) if width==5 else 0))
        result.append(rows)
    book.close()
    return result
def rank(files,limit):
    everyone=[read(path,n) for n,path in enumerate(files,1)]
    for person,(targets,_) in enumerate(everyone,1):
        choices=[]
        for company,row,_ in targets:
            for other,(_,links) in enumerate(everyone,1):
                if person==other:continue
                for name,line,strength in links:
                    if company==name:
                        choices.append((strength,row,other,line))
        picked=[];seen=set()
        for level,row,other,line in sorted(choices):
            if (row,other) in seen:continue
            seen.add((row,other))
            picked.append({'строка цели':row,'поможет участник':other,'строка выхода':line,'связь':levels[level]})
        print(json.dumps({'участник':person,'целей':len(targets),'кандидатов':len(picked),'проверить':picked[:limit]},ensure_ascii=False))
if __name__=='__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('tables',type=Path,nargs='+')
    p.add_argument('--limit',type=int,default=5,choices=range(1,51))
    args=p.parse_args()
    if not DEFUSEDXML:p.error('Установи defusedxml из requirements.txt.')
    if not 2<=len({x.resolve() for x in args.tables})==len(args.tables)<=6:
        p.error('Выбери от двух до шести разных таблиц.')
    try:rank(args.tables,args.limit)
    except ValueError as ex:p.error(str(ex))
    except Exception:p.error('Не удалось прочитать таблицы. Проверь формат XLSX.')
