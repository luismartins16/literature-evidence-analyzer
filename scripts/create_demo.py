"""Create a clearly labeled test template. Never substitutes for the real FRA matrix."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.datavalidation import DataValidation
from config.settings import data_root


def create(path: Path):
    workbook = Workbook()
    readme = workbook.active
    readme.title = 'README'
    readme.append(['DEMONSTRATION FIXTURE — NOT THE FRA EVIDENCE MATRIX'])
    readme.append(['For software verification only. Connect the actual workbook through the interface.'])
    for name,headers in [('A_Study',['Study_ID','Title','Authors','Year','DOI','Participants']),
                         ('E_Validation',['Study_ID','Validation','Performance metrics','Validation level']),
                         ('F_XAI',['Study_ID','XAI','Explainability level'])]:
        sheet = workbook.create_sheet(name)
        sheet.append(headers)
        sheet.append([None]*len(headers))
        sheet.freeze_panes = 'B2'
        for cell in sheet[1]:
            cell.font = Font(bold=True,color='FFFFFF')
            cell.fill = PatternFill('solid',fgColor='237C83')
            cell.alignment = Alignment(wrap_text=True)
        for col in range(1,len(headers)+1):
            sheet.column_dimensions[sheet.cell(1,col).column_letter].width = 28 if col==1 else 42
            sheet.cell(2,col).alignment = Alignment(wrap_text=True,vertical='top')
        table = Table(displayName=name.replace('_','')+'Demo',ref=f'A1:{sheet.cell(1,len(headers)).column_letter}2')
        table.tableStyleInfo = TableStyleInfo(name='TableStyleMedium2',showRowStripes=True)
        sheet.add_table(table)
    workbook.create_sheet('PRISMA').append(['DEMO: manually maintained methodology counts'])
    path.parent.mkdir(parents=True,exist_ok=True)
    workbook.save(path)
    return path


if __name__=='__main__':
    destination = data_root()/'input/DEMONSTRATION_ONLY.xlsx'
    if destination.exists():
        raise SystemExit('Demo already exists; leave existing files intact.')
    print(create(destination))
