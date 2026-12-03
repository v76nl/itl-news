/**
 * 人手判定用の Google スプレッドシートを準備・回収する Apps Script
 *
 * 判定者用CSV (annotation_<日時>.csv) をインポートした「親ファイル」に貼り付けて使う。
 * 手順は docs/annotation-guideline.md と README の「人手判定用データの書き出し」を参照。
 *
 * 親ファイルのタブ
 *   判定      : インポートしたCSV。判定者用ファイルの元になる
 *   判定基準  : 判定者用ファイルにも複製される
 *   A / B     : 「回収」で各判定者の判定を値として写す
 *   比較      : 2人の判定を並べ、不一致の行に最終判断を付ける。分担した行は担当者の判定を正解にする
 *   一致度    : 2人の判定の一致率と Cohen の κ
 */

const CONFIG = {
  // 判定者の名前。email を空にすると「リンクを知っている全員が編集可」で共有し、リンクを本人に送る
  // email を書いた場合は、その Google アカウントだけを編集者にする。メールアドレスはこのエディタの中だけに書き、リポジトリには入れない
  judges: [
    { key: 'A', name: '判定者A', email: '' },
    { key: 'B', name: '判定者B', email: '' },
  ],
  round: 'round2',
  // 先頭の何件を試行にするか。0 なら試行をせず、判定者用ファイルを作った時点で担当の行をすべて表示する
  pilotRows: 0,
  // 先頭の何件を2人とも判定するか (一致度を測る分)。それより後は、ID が奇数なら1人目、偶数なら2人目が判定する
  // null なら全件を2人とも判定する
  sharedRows: 100,
};

const SHEET = { judge: '判定', guide: '判定基準', compare: '比較', kappa: '一致度' };
const COL = { id: 1, source: 2, title: 3, url: 4, date: 5, yes: 6, no: 7, maybe: 8, note: 9, progress: 10 };
const LABELS = ['関係ある', '関係ない', '微妙'];
const COLOR = {
  headerBg: '#1A1A1A',
  headerFg: '#FFFFFF',
  done: '#F2F2F2',
  conflictBg: '#FCE4E8',
  conflictFg: '#B00030',
};
const PROP_FILES = 'judgeFileIds';

function onOpen() {
  SpreadsheetApp.getUi()
    .createMenu('人手判定')
    .addItem('1. 判定タブと判定基準タブを整える', 'setupTemplate')
    .addItem('2. 判定者用ファイルを作って共有する', 'createJudgeFiles')
    .addSeparator()
    .addItem('3. 試行を始める (先頭の試行分だけ表示)', 'startPilot')
    .addItem('4. 本番を始める (担当の行をすべて表示)', 'startMain')
    .addSeparator()
    .addItem('5. 判定を回収する', 'collect')
    .addSeparator()
    .addItem('6. 共有を止める (回収を終えたあと)', 'stopSharing')
    .addToUi();
}

// 1. 判定タブと判定基準タブを整える ---------------------------------------------

function setupTemplate() {
  const ss = SpreadsheetApp.getActive();
  const sheet = ss.getSheetByName(SHEET.judge);
  if (!sheet) {
    throw new Error(`「${SHEET.judge}」タブがありません。判定者用CSVをインポートし、タブ名を「${SHEET.judge}」にしてください`);
  }
  formatJudgeSheet(sheet);
  buildGuideSheet(ss);
  buildCompareSheets(ss);
  ss.setActiveSheet(sheet);
  SpreadsheetApp.getUi().alert('判定タブ・判定基準タブ・集計用のタブを整えました。内容を確かめてから「2. 判定者用ファイルを作って共有する」を実行してください');
}

function formatJudgeSheet(sheet) {
  const last = sheet.getLastRow();
  const rows = last - 1;
  const header = sheet.getRange(1, 1, 1, COL.note);

  header.setBackground(COLOR.headerBg).setFontColor(COLOR.headerFg).setFontWeight('bold').setVerticalAlignment('middle');
  sheet.setFrozenRows(1);
  sheet.setRowHeight(1, 32);

  [[COL.id, 48], [COL.source, 120], [COL.title, 520], [COL.url, 56], [COL.date, 124], [COL.yes, 72], [COL.no, 72], [COL.maybe, 56], [COL.note, 240], [COL.progress, 160]]
    .forEach(([col, width]) => sheet.setColumnWidth(col, width));

  const body = sheet.getRange(2, 1, rows, COL.note);
  body.setVerticalAlignment('middle');
  sheet.getRange(2, COL.title, rows, 1).setWrap(true);
  sheet.getRange(2, COL.note, rows, 1).setWrap(true);
  sheet.getRange(2, COL.id, rows, 1).setHorizontalAlignment('right');
  sheet.getRange(1, COL.yes, rows + 1, 3).setHorizontalAlignment('center');

  // URL を「開く」というリンクにして、列を狭く保つ
  // 2回目以降の実行では、すでに「開く」になっているセルのリンク先を引き継ぐ
  const urlRange = sheet.getRange(2, COL.url, rows, 1);
  const linked = urlRange.getRichTextValues().map(([cell]) => {
    const url = cell.getLinkUrl() || cell.getText();
    if (!url.startsWith('http')) return [cell];
    return [SpreadsheetApp.newRichTextValue().setText('開く').setLinkUrl(url).build()];
  });
  urlRange.setRichTextValues(linked);

  sheet.getRange(2, COL.yes, rows, 3).insertCheckboxes();

  const progress = sheet.getRange(1, COL.progress);
  progress.setFormula('="進み具合 "&COUNTIF(F2:H,TRUE)&" / "&COUNTA(A2:A)');
  progress.setBackground(COLOR.headerBg).setFontColor(COLOR.headerFg).setFontWeight('bold');

  const target = sheet.getRange(2, 1, rows, COL.note);
  sheet.setConditionalFormatRules([
    SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=COUNTIF($F2:$H2,TRUE)>1')
      .setBackground(COLOR.conflictBg).setFontColor(COLOR.conflictFg)
      .setRanges([target]).build(),
    SpreadsheetApp.newConditionalFormatRule()
      .whenFormulaSatisfied('=COUNTIF($F2:$H2,TRUE)=1')
      .setBackground(COLOR.done)
      .setRanges([target]).build(),
  ]);

  const extraCols = sheet.getMaxColumns() - COL.progress;
  if (extraCols > 0) sheet.deleteColumns(COL.progress + 1, extraCols);
}

function buildGuideSheet(ss) {
  const sheet = ss.getSheetByName(SHEET.guide) || ss.insertSheet(SHEET.guide);
  sheet.clear();
  // 細かい基準は渡さず、判定者それぞれの「iTLらしさ」の感覚で付けてもらう (docs/annotation-guideline.md)
  const rows = [
    ['問い', 'このニュースは「iTLらしい」か'],
    ['', ''],
    ['iTLとは', '中央大学国際情報学部 (Information Technology & Law)。次の3つを合わせて学び、国際社会の情報の問題を考える学部'],
    ['', '情報の仕組み / 情報の法 / グローバル教養'],
    ['', ''],
    ['付け方', '1行に1つ、関係ある・関係ない・微妙のどれかにチェックを付ける。2つ付けると赤くなる'],
    ['', 'タイトルだけで判断する。分からないときだけ「開く」で記事を読み、備考に「開いた」と書く'],
    ['', '迷ったら「微妙」でよい。そのときは、迷った理由を備考に一言書く'],
    ['', 'もう1人の判定者とは相談しない。正解はないので、自分の感覚で付ける'],
  ];
  sheet.getRange(1, 1, rows.length, 2).setValues(rows).setVerticalAlignment('top').setWrap(true);
  sheet.setColumnWidth(1, 120);
  sheet.setColumnWidth(2, 640);
  sheet.getRange('A1').setFontSize(14).setFontWeight('bold');
  sheet.getRange(3, 1, rows.length - 2, 1).setFontWeight('bold');
  sheet.setHiddenGridlines(true);
}

// 親ファイルの集計用タブ ---------------------------------------------------------

function buildCompareSheets(ss) {
  CONFIG.judges.forEach(j => ss.getSheetByName(j.key) || ss.insertSheet(j.key));

  const compare = ss.getSheetByName(SHEET.compare) || ss.insertSheet(SHEET.compare);
  compare.clear();
  const [a, b] = CONFIG.judges.map(j => j.key);
  const labelOf = key =>
    `=ARRAYFORMULA(IF('${key}'!A2:A="",,IF(('${key}'!F2:F=TRUE)+('${key}'!G2:G=TRUE)+('${key}'!H2:H=TRUE)>1,"重複",` +
    `IF('${key}'!F2:F=TRUE,"関係ある",IF('${key}'!G2:G=TRUE,"関係ない",IF('${key}'!H2:H=TRUE,"微妙",""))))))`;
  compare.getRange(1, 1, 1, 11).setValues([['ID', '媒体', 'タイトル', a, b, '状態', '最終判断', '正解', `${a}の備考`, `${b}の備考`, 'IDの確認']]);
  compare.getRange('A2').setFormula(`=IFERROR(FILTER('${a}'!A2:C,'${a}'!A2:A<>""))`);
  compare.getRange('D2').setFormula(labelOf(a));
  compare.getRange('E2').setFormula(labelOf(b));
  // 分担した行 (sharedRows より後) は、担当者の判定だけを見る
  const shared = sharedLimit();
  const pending = col => `(${col}2:${col}="")+(${col}2:${col}="重複")>0`;
  compare.getRange('F2').setFormula(
    `=ARRAYFORMULA(IF(A2:A="",,IF(A2:A>${shared},IF(MOD(A2:A,2)=1,IF(${pending('D')},"未判定","分担"),IF(${pending('E')},"未判定","分担")),` +
    `IF((D2:D="")+(E2:E="")+(D2:D="重複")+(E2:E="重複")>0,"未判定",IF(D2:D=E2:E,"一致","不一致")))))`
  );
  compare.getRange('H2').setFormula(
    '=ARRAYFORMULA(IF(A2:A="",,IF(G2:G<>"",G2:G,IF(F2:F="一致",D2:D,IF(F2:F="分担",IF(MOD(A2:A,2)=1,D2:D,E2:E),"")))))'
  );
  compare.getRange('I2').setFormula(`=ARRAYFORMULA(IF(A2:A="",,'${a}'!I2:I))`);
  compare.getRange('J2').setFormula(`=ARRAYFORMULA(IF(A2:A="",,'${b}'!I2:I))`);
  // 2人のファイルで行の並びがずれていないかを確かめる
  compare.getRange('K2').setFormula(`=ARRAYFORMULA(IF(A2:A="",,IF('${a}'!A2:A='${b}'!A2:A,"","ずれ")))`);

  const maxRows = Math.max(compare.getMaxRows() - 1, 1);
  compare.getRange(2, 7, maxRows, 1).setDataValidation(
    SpreadsheetApp.newDataValidation().requireValueInList(LABELS, true).setAllowInvalid(false).build()
  );
  compare.getRange(1, 1, 1, 11).setBackground(COLOR.headerBg).setFontColor(COLOR.headerFg).setFontWeight('bold');
  compare.setFrozenRows(1);
  compare.setColumnWidth(3, 480);
  compare.getRange('C:C').setWrap(true);
  if (compare.getFilter()) compare.getFilter().remove();
  compare.getRange(1, 1, compare.getMaxRows(), 11).createFilter();

  buildKappaSheet(ss, a, b);
}

function buildKappaSheet(ss, a, b) {
  const sheet = ss.getSheetByName(SHEET.kappa) || ss.insertSheet(SHEET.kappa);
  sheet.clear();
  sheet.getRange('A1').setValue(`行: ${a} / 列: ${b}`).setFontWeight('bold');
  sheet.getRange(2, 2, 1, 3).setValues([LABELS]);
  LABELS.forEach((rowLabel, i) => {
    sheet.getRange(3 + i, 1).setValue(rowLabel);
    LABELS.forEach((_, k) => {
      sheet.getRange(3 + i, 2 + k).setFormula(`=COUNTIFS('${SHEET.compare}'!D:D,$A${3 + i},'${SHEET.compare}'!E:E,${String.fromCharCode(66 + k)}$2)`);
    });
  });
  const stats = [
    ['2人とも判定した件数', '=SUM(B3:D5)'],
    ['一致率', '=IF(B7=0,"",(B3+C4+D5)/B7)'],
    ['偶然の一致率', '=IF(B7=0,"",SUMPRODUCT(MMULT(B3:D5,{1;1;1}),TRANSPOSE(MMULT({1,1,1},B3:D5)))/B7^2)'],
    ['Cohen の κ', '=IF(B7=0,"",(B8-B9)/(1-B9))'],
  ];
  sheet.getRange(7, 1, stats.length, 2).setValues(stats);
  sheet.getRange('B8:B10').setNumberFormat('0.000');
  sheet.setColumnWidth(1, 160);
}

// 2. 判定者用ファイルを作って共有する ---------------------------------------------

function createJudgeFiles() {
  const ui = SpreadsheetApp.getUi();
  const props = PropertiesService.getDocumentProperties();
  if (props.getProperty(PROP_FILES)) {
    const answer = ui.alert('判定者用ファイルはすでに作ってあります。もう一度作りますか？ (前のファイルは残ります)', ui.ButtonSet.YES_NO);
    if (answer !== ui.Button.YES) return;
  }

  const src = SpreadsheetApp.getActive();
  const missing = [SHEET.judge, SHEET.guide].filter(sheetName => !src.getSheetByName(sheetName));
  if (missing.length) {
    ui.alert(
      `「${missing.join('」「')}」タブがありません。\n` +
      `判定者用CSVをインポートしたタブの名前を「${SHEET.judge}」にし、「1. 判定タブと判定基準タブを整える」を実行してから、もう一度実行してください`
    );
    return;
  }
  const ids = {};
  const lines = [];
  CONFIG.judges.forEach((judge, judgeIndex) => {
    const name = `人手判定_${CONFIG.round}_${judge.name}`;
    const dst = SpreadsheetApp.create(name);
    // copyTo はシートだけを写し、このスクリプトは写さない
    [SHEET.judge, SHEET.guide].forEach(sheetName => {
      src.getSheetByName(sheetName).copyTo(dst).setName(sheetName);
    });
    dst.getSheets().filter(s => ![SHEET.judge, SHEET.guide].includes(s.getName())).forEach(s => dst.deleteSheet(s));

    protectJudgeFile(dst);
    const sheet = dst.getSheetByName(SHEET.judge);
    setProgressFormula(sheet, judgeIndex);
    if (CONFIG.pilotRows > 0) hideAfterPilot(sheet);
    else showAssigned(sheet, judgeIndex);

    const file = DriveApp.getFileById(dst.getId());
    if (judge.email) {
      file.addEditor(judge.email);
    } else {
      // 保護をかけてあるので、リンクから入った人もチェックボックスと備考の列しか編集できない
      file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.EDIT);
    }
    ids[judge.key] = dst.getId();
    lines.push(`${judge.name} (${judge.email ? 'メールで共有' : 'リンクで共有'}): ${dst.getUrl()}`);
  });
  props.setProperty(PROP_FILES, JSON.stringify(ids));
  ui.alert(
    `判定者用ファイルを作って共有しました。${CONFIG.pilotRows > 0 ? `最初は先頭の${CONFIG.pilotRows}件だけを` : '担当の行をすべて'}表示しています。\n` +
    `リンクで共有したファイルは、そのリンクを本人にだけ送ってください。\n\n${lines.join('\n')}`
  );
}

// 6. 共有を止める ----------------------------------------------------------------

function stopSharing() {
  const ui = SpreadsheetApp.getUi();
  const answer = ui.alert('判定者用ファイルの共有を止めます。止める前に「5. 判定を回収する」を実行しましたか？', ui.ButtonSet.YES_NO);
  if (answer !== ui.Button.YES) return;
  judgeFiles().forEach(({ judge, ss }) => {
    const file = DriveApp.getFileById(ss.getId());
    file.setSharing(DriveApp.Access.PRIVATE, DriveApp.Permission.NONE);
    if (judge.email) file.removeEditor(judge.email);
  });
  ui.alert('判定者用ファイルの共有を止めました。ファイルはあなたのドライブに残っています');
}

function protectJudgeFile(ss) {
  const me = Session.getEffectiveUser();
  [SHEET.judge, SHEET.guide].forEach(sheetName => {
    const sheet = ss.getSheetByName(sheetName);
    const protection = sheet.protect().setDescription('判定者はチェックボックスと備考だけを編集する');
    if (sheetName === SHEET.judge) {
      protection.setUnprotectedRanges([sheet.getRange(2, COL.yes, sheet.getLastRow() - 1, 4)]);
    }
    protection.addEditor(me);
    protection.removeEditors(protection.getEditors().filter(u => u.getEmail() !== me.getEmail()));
    if (protection.canDomainEdit()) protection.setDomainEdit(false);
  });
}

// 3・4. 試行と本番 --------------------------------------------------------------

function judgeFiles() {
  const raw = PropertiesService.getDocumentProperties().getProperty(PROP_FILES);
  if (!raw) throw new Error('判定者用ファイルがまだありません。「2. 判定者用ファイルを作って共有する」を先に実行してください');
  const ids = JSON.parse(raw);
  return CONFIG.judges.map((j, index) => ({ judge: j, index, ss: SpreadsheetApp.openById(ids[j.key]) }));
}

// 2人とも判定する最後の ID。sharedRows が null なら全件を2人とも判定する
function sharedLimit() {
  return CONFIG.sharedRows == null ? 1e9 : CONFIG.sharedRows;
}

// その判定者が判定する ID か。分担する行は、ID が奇数なら1人目、偶数なら2人目
function isAssigned(id, judgeIndex) {
  return id <= sharedLimit() || id % 2 === (judgeIndex === 0 ? 1 : 0);
}

// 進み具合の分母を、その判定者の担当の件数にする
function setProgressFormula(sheet, judgeIndex) {
  const ids = sheet.getRange(2, COL.id, sheet.getLastRow() - 1, 1).getValues().map(([id]) => Number(id));
  const total = ids.filter(id => isAssigned(id, judgeIndex)).length;
  sheet.getRange(1, COL.progress).setFormula(`="進み具合 "&COUNTIF(F2:H,TRUE)&" / ${total}"`);
}

// 担当の行だけを表示する。担当でない行は、続けて並ぶ範囲ごとにまとめて隠す
function showAssigned(sheet, judgeIndex) {
  const last = sheet.getLastRow();
  sheet.showRows(2, last - 1);
  const ids = sheet.getRange(2, COL.id, last - 1, 1).getValues().map(([id]) => Number(id));
  let start = null;
  ids.forEach((id, i) => {
    const row = i + 2;
    if (!isAssigned(id, judgeIndex)) {
      if (start === null) start = row;
    } else if (start !== null) {
      sheet.hideRows(start, row - start);
      start = null;
    }
  });
  if (start !== null) sheet.hideRows(start, last + 1 - start);
}

function hideAfterPilot(sheet) {
  const last = sheet.getLastRow();
  sheet.showRows(2, last - 1);
  const firstHidden = CONFIG.pilotRows + 2;
  if (last >= firstHidden) sheet.hideRows(firstHidden, last - firstHidden + 1);
}

function startPilot() {
  judgeFiles().forEach(({ ss }) => hideAfterPilot(ss.getSheetByName(SHEET.judge)));
  SpreadsheetApp.getUi().alert(`判定者用ファイルで、先頭の${CONFIG.pilotRows}件だけを表示しました`);
}

function startMain() {
  judgeFiles().forEach(({ ss, index }) => showAssigned(ss.getSheetByName(SHEET.judge), index));
  SpreadsheetApp.getUi().alert('判定者用ファイルで、担当の行をすべて表示しました');
}

// 5. 判定を回収する --------------------------------------------------------------

function collect() {
  const src = SpreadsheetApp.getActive();
  const lines = [];
  judgeFiles().forEach(({ judge, index, ss }) => {
    const from = ss.getSheetByName(SHEET.judge);
    const values = from.getRange(1, 1, from.getLastRow(), COL.note).getValues();
    const to = src.getSheetByName(judge.key) || src.insertSheet(judge.key);
    to.clearContents();
    to.getRange(1, 1, values.length, COL.note).setValues(values);
    const assigned = values.slice(1).filter(r => isAssigned(Number(r[COL.id - 1]), index));
    const done = assigned.filter(r => [r[COL.yes - 1], r[COL.no - 1], r[COL.maybe - 1]].filter(v => v === true).length === 1).length;
    lines.push(`${judge.name}: ${done} / ${assigned.length} 件`);
  });
  SpreadsheetApp.getUi().alert(`判定を回収しました (${new Date().toLocaleString('ja-JP')})\n\n${lines.join('\n')}`);
}
