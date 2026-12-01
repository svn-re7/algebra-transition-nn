[CmdletBinding(DefaultParameterSetName = 'Convert')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Convert')]
    [string]$Csv,

    [Parameter(Mandatory, ParameterSetName = 'Convert')]
    [string]$Workbook,

    [Parameter(Mandatory, ParameterSetName = 'Capture')]
    [long]$ExcelWindow,

    [Parameter(Mandatory, ParameterSetName = 'Capture')]
    [string]$ExportCsv,

    [Parameter(ParameterSetName = 'Capture')]
    [int]$ExpectedRows,

    [Parameter(ParameterSetName = 'Capture')]
    [int]$ExpectedColumns
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$culture = [Globalization.CultureInfo]::InvariantCulture

if ($PSCmdlet.ParameterSetName -eq 'Convert') {
    $file = [IO.Path]::GetFullPath($Csv)
    $destination = [IO.Path]::GetFullPath($Workbook)
    $lines = [IO.File]::ReadAllLines($file)
    if ($lines.Count -lt 2) { throw "Нет примеров в $file" }
    $header = $lines[0].Split(',')
    $expectedHeader = @((1..($header.Count - 1) | ForEach-Object { "x$_" })) + 'd1'
    if (($header -join ',') -cne ($expectedHeader -join ',')) {
        throw "Неверные заголовки в $file"
    }

    $cells = [object[,]]::new($lines.Count, $header.Count)
    for ($column = 0; $column -lt $header.Count; $column++) {
        $cells[0, $column] = $header[$column]
    }
    for ($row = 1; $row -lt $lines.Count; $row++) {
        $items = $lines[$row].Split(',')
        if ($items.Count -ne $header.Count) { throw "Неверное число полей в строке $($row + 1)" }
        for ($column = 0; $column -lt $items.Count; $column++) {
            $number = [double]::Parse($items[$column], [Globalization.NumberStyles]::Float, $culture)
            if ([double]::IsInfinity($number) -or [double]::IsNaN($number)) {
                throw "Неконечное число в строке $($row + 1), столбце $($column + 1)"
            }
            $cells[$row, $column] = $number
        }
    }

    $excel = New-Object -ComObject Excel.Application
    try {
        $excel.DisplayAlerts = $false
        $book = $excel.Workbooks.Add()
        try {
            $sheet = $book.Worksheets.Item(1)
            $range = $sheet.Range($sheet.Cells.Item(1, 1), $sheet.Cells.Item($lines.Count, $header.Count))
            $range.Value2 = $cells
            $book.SaveAs($destination, 51)
        } finally {
            $book.Close($false)
        }
    } finally {
        $excel.Quit()
        [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($excel)
    }
    Write-Output $destination
    return
}

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class Lr8ExcelWindow
{
    private delegate bool EnumProc(IntPtr handle, IntPtr extra);

    [DllImport("user32.dll")]
    private static extern bool EnumChildWindows(IntPtr parent, EnumProc callback, IntPtr extra);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassName(IntPtr handle, StringBuilder name, int capacity);

    [DllImport("oleacc.dll")]
    private static extern int AccessibleObjectFromWindow(
        IntPtr handle, uint id, ref Guid iid, [MarshalAs(UnmanagedType.Interface)] out object result);

    public static object GetNativeModel(IntPtr top)
    {
        IntPtr child = IntPtr.Zero;
        EnumChildWindows(top, delegate(IntPtr handle, IntPtr extra) {
            var name = new StringBuilder(128);
            GetClassName(handle, name, name.Capacity);
            if (name.ToString() != "EXCEL7") return true;
            child = handle;
            return false;
        }, IntPtr.Zero);
        if (child == IntPtr.Zero) throw new InvalidOperationException("Excel worksheet window not found");
        Guid dispatch = new Guid("00020400-0000-0000-C000-000000000046");
        object model;
        int hr = AccessibleObjectFromWindow(child, 0xfffffff0, ref dispatch, out model);
        if (hr != 0) Marshal.ThrowExceptionForHR(hr);
        return model;
    }
}
'@

$deadline = [DateTime]::UtcNow.AddMinutes(30)
$values = $null
do {
    try {
        $native = [Lr8ExcelWindow]::GetNativeModel([IntPtr]$ExcelWindow)
        $sheet = $native.ActiveSheet
        $book = $sheet.Parent
        $excel = $book.Application
        if ($ExpectedRows -eq 0 -or $ExpectedColumns -eq 0 -or
            $null -ne $sheet.Cells.Item($ExpectedRows, $ExpectedColumns).Value2) {
            $values = $sheet.UsedRange.Value2
        }
    } catch [Runtime.InteropServices.COMException] {
        if ($_.Exception.HResult -notin @(-2147418111, -2147417846, -2147024809)) { throw }
    } catch [System.Management.Automation.MethodInvocationException] {
        if ($_.Exception.InnerException -isnot [InvalidOperationException] -and
            $_.Exception.InnerException -isnot [Runtime.InteropServices.COMException]) { throw }
    }
    if ($null -eq $values) { Start-Sleep -Milliseconds 500 }
} until ($null -ne $values -or [DateTime]::UtcNow -ge $deadline)
if ($values -isnot [array] -or $values.Rank -ne 2 -or $values.GetLength(0) -lt 2) {
    throw 'Выгрузка не содержит таблицы прогнозов'
}
if (($ExpectedRows -gt 0 -and $values.GetLength(0) -ne $ExpectedRows) -or
    ($ExpectedColumns -gt 0 -and $values.GetLength(1) -ne $ExpectedColumns)) {
    throw 'Размер выгрузки LR8 не совпадает с размером входной таблицы'
}

$firstRow = $values.GetLowerBound(0)
$firstColumn = $values.GetLowerBound(1)
$lastRow = $values.GetUpperBound(0)
$lastColumn = $values.GetUpperBound(1)
$headers = @($firstColumn..$lastColumn | ForEach-Object { [string]$values[$firstRow, $_] })
if ($headers[0] -cne 'x1' -or 'y1' -cnotin $headers -or -not [string]::IsNullOrEmpty($book.Path)) {
    throw 'Открытая книга не является новой выгрузкой LR8'
}

$target = [IO.Path]::GetFullPath($ExportCsv)
$stream = [IO.StreamWriter]::new($target, $false, [Text.UTF8Encoding]::new($false))
try {
    $stream.WriteLine(($headers -join ','))
    for ($row = $firstRow + 1; $row -le $lastRow; $row++) {
        $line = @($firstColumn..$lastColumn | ForEach-Object {
            [Convert]::ToString($values[$row, $_], $culture)
        })
        $stream.WriteLine(($line -join ','))
    }
} finally {
    $stream.Dispose()
}
$book.Close($false)
if ($excel.Workbooks.Count -eq 0) { $excel.Quit() }
Write-Output $target
