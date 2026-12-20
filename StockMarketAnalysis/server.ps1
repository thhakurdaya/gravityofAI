param(
    [int]$Port = 8787
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Cache = @{
    Data = $null
    Timestamp = [datetime]::MinValue
}
$CacheSeconds = 300
$CompanyCache = @{}
$CompanyCacheTimes = @{}

$MarketSymbols = @(
    @{ Name = "NIFTY 50"; Symbol = "^NSEI"; Source = "Yahoo Finance" },
    @{ Name = "SENSEX"; Symbol = "^BSESN"; Source = "Yahoo Finance" },
    @{ Name = "NIFTY BANK"; Symbol = "^NSEBANK"; Source = "Yahoo Finance" }
)

$NewsQueries = @(
    @{ Topic = "Indian market"; Query = "Indian stock market" },
    @{ Topic = "RBI policy"; Query = "RBI monetary policy India" },
    @{ Topic = "Nifty"; Query = "Nifty 50 India" },
    @{ Topic = "Banking"; Query = "Indian banking stocks" },
    @{ Topic = "IT"; Query = "Indian IT stocks" },
    @{ Topic = "Energy"; Query = "Indian energy stocks" }
)

$PositiveWords = @(
    "gain", "gains", "rally", "rises", "rose", "surge", "surges", "soar", "soars",
    "upgrade", "upbeat", "bullish", "record high", "buy", "growth", "strong",
    "recovery", "optimism", "beats", "profit", "positive", "boost", "jump"
)
$NegativeWords = @(
    "fall", "falls", "drop", "drops", "slump", "slumps", "crash", "decline",
    "downgrade", "bearish", "sell", "weak", "loss", "losses", "negative",
    "concern", "risk", "risk-off", "cuts", "cut", "warns", "recession"
)

function Get-JsonFromUrl {
    param([string]$Url)

    $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -UserAgent "Mozilla/5.0 (Windows NT 10.0; Win64; x64)" -TimeoutSec 15
    return $response.Content | ConvertFrom-Json
}

function Get-MarketSnapshot {
    $items = @()
    foreach ($market in $MarketSymbols) {
        try {
            $url = "https://query1.finance.yahoo.com/v8/finance/chart/{0}?interval=1d&range=5d" -f [uri]::EscapeDataString($market.Symbol)
            $json = Get-JsonFromUrl -Url $url
            $result = $json.chart.result[0]
            if (-not $result) {
                throw "Yahoo returned no chart result"
            }

            $closes = @($result.indicators.quote[0].close | Where-Object { $null -ne $_ })
            $latest = [double]$closes[-1]
            $previous = [double]$closes[-2]
            $change = $latest - $previous
            $changePct = if ($previous -ne 0) { ($change / $previous) * 100 } else { 0 }

            $items += [pscustomobject]@{
                name = $market.Name
                symbol = $market.Symbol
                price = [math]::Round($latest, 2)
                change = [math]::Round($change, 2)
                changePercent = [math]::Round($changePct, 2)
                direction = if ($changePct -ge 0) { "up" } else { "down" }
                source = $market.Source
            }
        }
        catch {
            $items += [pscustomobject]@{
                name = $market.Name
                symbol = $market.Symbol
                error = $_.Exception.Message
                source = $market.Source
            }
        }
    }
    return $items
}

function Get-SentimentScore {
    param([string]$Text)

    $lower = $Text.ToLowerInvariant()
    $positive = 0
    $negative = 0
    foreach ($word in $PositiveWords) {
        if ($lower.Contains($word)) { $positive++ }
    }
    foreach ($word in $NegativeWords) {
        if ($lower.Contains($word)) { $negative++ }
    }

    if (($positive + $negative) -eq 0) {
        return 0
    }
    return [math]::Round((($positive - $negative) / ($positive + $negative)) * 100, 0)
}

function Get-NewsSnapshot {
    $articles = @()
    $topicScores = @{}

    foreach ($queryInfo in $NewsQueries) {
        try {
            $encoded = [uri]::EscapeDataString($queryInfo.Query)
            $url = "https://news.google.com/rss/search?q=$encoded%20when%3A1d&hl=en-IN&gl=IN&ceid=IN%3Aen"
            $xml = [xml](Invoke-WebRequest -UseBasicParsing -Uri $url -UserAgent "Mozilla/5.0" -TimeoutSec 15).Content
            $items = @($xml.rss.channel.item)
            $scoreTotal = 0
            $count = 0

            foreach ($item in $items | Select-Object -First 8) {
                $title = [string]$item.title
                $link = [string]$item.link
                $published = [string]$item.pubDate
                $source = [string]$item.source.'#text'
                if ([string]::IsNullOrWhiteSpace($source)) {
                    $source = "Google News"
                }
                $score = Get-SentimentScore -Text $title
                $scoreTotal += $score
                $count++

                $articles += [pscustomobject]@{
                    title = $title
                    url = $link
                    source = $source
                    published = $published
                    topic = $queryInfo.Topic
                    sentiment = $score
                }
            }

            $topicScores[$queryInfo.Topic] = if ($count -gt 0) {
                [math]::Round($scoreTotal / $count, 0)
            } else {
                0
            }
        }
        catch {
            $topicScores[$queryInfo.Topic] = $null
        }
    }

    $deduped = @($articles | Sort-Object -Property title -Unique)
    $topArticles = @($deduped | Select-Object -First 18)
    $topics = @()
    foreach ($queryInfo in $NewsQueries) {
        $score = $topicScores[$queryInfo.Topic]
        if ($null -ne $score) {
            $topics += [pscustomobject]@{
                topic = $queryInfo.Topic
                sentiment = [int]$score
                direction = if ($score -gt 15) { "bullish" } elseif ($score -lt -15) { "bearish" } else { "neutral" }
            }
        }
    }

    return @{
        Articles = $topArticles
        Topics = $topics
    }
}

function Get-ScanData {
    $markets = @(Get-MarketSnapshot)
    $news = Get-NewsSnapshot
    $articleScores = @($news.Articles | ForEach-Object { [int]$_.sentiment })
    $overallScore = if ($articleScores.Count -gt 0) {
        [math]::Round(($articleScores | Measure-Object -Average).Average, 0)
    } else {
        0
    }

    $marketScores = @($markets | Where-Object { $_.changePercent } | ForEach-Object { [math]::Min(100, [math]::Max(-100, [double]$_.changePercent * 10)) })
    if ($marketScores.Count -gt 0) {
        $marketScore = [math]::Round(($marketScores | Measure-Object -Average).Average, 0)
        $overallScore = [math]::Round(($overallScore + $marketScore) / 2, 0)
    }

    $trend = if ($overallScore -gt 15) {
        "Bullish"
    } elseif ($overallScore -lt -15) {
        "Bearish"
    } else {
        "Neutral"
    }

    return [pscustomobject]@{
        scannedAt = (Get-Date).ToString("s")
        trend = $trend
        score = [int]$overallScore
        markets = $markets
        topics = $news.Topics
        articles = $news.Articles
        disclaimer = "Informational dashboard only. Not investment advice."
    }
}

    function Convert-HtmlToText {
        param([string]$Html)

        if ([string]::IsNullOrWhiteSpace($Html)) {
            return ""
        }

        $text = [regex]::Replace($Html, "(?is)<script.*?</script>", " ")
        $text = [regex]::Replace($text, "(?is)<style.*?</style>", " ")
        $text = [regex]::Replace($text, "(?is)<[^>]+>", " ")
        $text = [System.Net.WebUtility]::HtmlDecode($text)
        return ([regex]::Replace($text, "\s+", " ")).Trim()
    }

    function Get-SectionHtml {
        param([string]$Html, [string]$Id)

        $pattern = '(?is)<section[^>]*id="' + [regex]::Escape($Id) + '"[^>]*>.*?</section>'
        $match = [regex]::Match($Html, $pattern)
        if ($match.Success) {
            return $match.Value
        }
        return ""
    }

    function Get-TableData {
        param([string]$Html, [int]$Limit = 8)

        $tableMatch = [regex]::Match($Html, "(?is)<table[^>]*>(.*?)</table>")
        if (-not $tableMatch.Success) {
            return $null
        }

        $tableHtml = $tableMatch.Groups[1].Value
        $headers = @(
            [regex]::Matches($tableHtml, "(?is)<th[^>]*>(.*?)</th>") |
                ForEach-Object { Convert-HtmlToText -Html $_.Groups[1].Value }
        )

        $rows = @()
        foreach ($rowMatch in [regex]::Matches($tableHtml, "(?is)<tr[^>]*>(.*?)</tr>")) {
            if ($rowMatch.Groups[1].Value -match '<th') {
                continue
            }
            $cells = @(
                [regex]::Matches($rowMatch.Groups[1].Value, "(?is)<t(?:d|h)[^>]*>(.*?)</t(?:d|h)>") |
                    ForEach-Object { Convert-HtmlToText -Html $_.Groups[1].Value }
            )
            if ($cells.Count -lt 2) {
                continue
            }

            $row = [ordered]@{
                label = $cells[0]
                values = @($cells | Select-Object -Skip 1)
            }
            $rows += [pscustomobject]$row
            if ($rows.Count -ge $Limit) {
                break
            }
        }

        return [pscustomobject]@{
            headers = $headers
            rows = $rows
        }
    }

    function Get-CompanyData {
        param([string]$Code)

        if ($Code -notmatch '^[A-Za-z0-9&.-]+$') {
            throw "Company code contains unsupported characters."
        }

        $url = "https://www.screener.in/company/{0}/consolidated/" -f [uri]::EscapeDataString($Code.ToUpperInvariant())
        $response = Invoke-WebRequest -UseBasicParsing -Uri $url -UserAgent "Mozilla/5.0 (Windows NT 10.0; Win64; x64)" -TimeoutSec 20
        $html = $response.Content

        $name = ""
        $nameMatch = [regex]::Match($html, '(?is)<h1[^>]*>.*?<span[^>]*>\s*([^<]+)\s*</span>\s*</h1>')
        if ($nameMatch.Success) {
            $name = $nameMatch.Groups[1].Value.Trim()
        }
        if ([string]::IsNullOrWhiteSpace($name)) {
            $titleMatch = [regex]::Match($html, '(?is)<title>(.*?)</title>')
            if ($titleMatch.Success) {
                $name = ([regex]::Replace($titleMatch.Groups[1].Value, '\s*\|.*$', "")).Trim()
            }
        }

        $price = ""
        $change = ""
        $priceMatch = [regex]::Match($html, '(?is)<div class="font-size-18 strong line-height-14">.*?(?:Rs\.?|[\u20B9])\s*([0-9,.]+).*?<span[^>]*class="[^"]*(up|down)[^"]*"[^>]*>.*?(-?[0-9.]+%)')
        if ($priceMatch.Success) {
            $price = $priceMatch.Groups[1].Value
            $change = $priceMatch.Groups[3].Value
        }

        $about = ""
        $aboutMatch = [regex]::Match($html, '(?is)<div class="sub show-more-box about"[^>]*>(.*?)</div>')
        if ($aboutMatch.Success) {
            $about = Convert-HtmlToText -Html $aboutMatch.Groups[1].Value
        }

        $keyPoints = ""
        $keyPointsMatch = [regex]::Match($html, '(?is)<div class="sub commentary always-show-more-box"[^>]*>(.*?)<div class="show-more-button"')
        if ($keyPointsMatch.Success) {
            $keyPoints = Convert-HtmlToText -Html $keyPointsMatch.Groups[1].Value
        }

        $ratios = @()
        foreach ($ratioMatch in [regex]::Matches($html, '(?is)<li[^>]*data-source="default"[^>]*>(.*?)</li>')) {
            $nameMatch = [regex]::Match($ratioMatch.Groups[1].Value, '(?is)<span class="name">(.*?)</span>')
            $valueMatch = [regex]::Match($ratioMatch.Groups[1].Value, '(?is)<span class="number">(.*?)</span>')
            if ($nameMatch.Success -and $valueMatch.Success) {
                $ratios += [pscustomobject]@{
                    name = Convert-HtmlToText -Html $nameMatch.Groups[1].Value
                    value = Convert-HtmlToText -Html $valueMatch.Groups[1].Value
                }
            }
        }

        $pros = @()
        $cons = @()
        $analysisHtml = Get-SectionHtml -Html $html -Id "analysis"
        $prosMatch = [regex]::Match($analysisHtml, '(?is)<div class="pros"[^>]*>(.*?)<div class="cons"')
        if ($prosMatch.Success) {
            $pros = @(
                [regex]::Matches($prosMatch.Groups[1].Value, '(?is)<li[^>]*>(.*?)</li>') |
                    ForEach-Object { Convert-HtmlToText -Html $_.Groups[1].Value }
            )
        }
        $consMatch = [regex]::Match($analysisHtml, '(?is)<div class="cons"[^>]*>(.*?)</div>\s*</div>')
        if ($consMatch.Success) {
            $cons = @(
                [regex]::Matches($consMatch.Groups[1].Value, '(?is)<li[^>]*>(.*?)</li>') |
                    ForEach-Object { Convert-HtmlToText -Html $_.Groups[1].Value }
            )
        }

        $quarterly = Get-TableData -Html (Get-SectionHtml -Html $html -Id "quarters") -Limit 9
        $profitLoss = Get-TableData -Html (Get-SectionHtml -Html $html -Id "profit-loss") -Limit 12
        $peers = Get-TableData -Html (Get-SectionHtml -Html $html -Id "peers") -Limit 7

        return [pscustomobject]@{
            code = $Code.ToUpperInvariant()
            name = $name
            price = $price
            change = $change
            about = $about
            keyPoints = $keyPoints
            ratios = $ratios
            pros = $pros
            cons = $cons
            quarterly = $quarterly
            profitLoss = $profitLoss
            peers = $peers
            sourceUrl = $url
            fetchedAt = (Get-Date).ToString("s")
            disclaimer = "Live company data sourced from Screener. For research only; not investment advice."
        }
    }

    function Get-CachedCompanyData {
        param([string]$Code)

        $key = $Code.ToUpperInvariant()
        $now = Get-Date
        if ($CompanyCache.ContainsKey($key) -and
            $CompanyCacheTimes.ContainsKey($key) -and
            ($now - $CompanyCacheTimes[$key]).TotalSeconds -le $CacheSeconds) {
            return $CompanyCache[$key]
        }

        $data = Get-CompanyData -Code $key
        $CompanyCache[$key] = $data
        $CompanyCacheTimes[$key] = $now
        return $data
    }

    function Get-RatioValue {
        param($Company, [string]$Name)

        $ratio = @($Company.ratios | Where-Object { $_.name -eq $Name } | Select-Object -First 1)
        if ($ratio.Count -gt 0) {
            return $ratio[0].value
        }
        return ""
    }

    function Get-TableValues {
        param($Table, [string]$Label)

        if ($null -eq $Table -or $null -eq $Table.rows) {
            return @()
        }
        $row = @($Table.rows | Where-Object { $_.label -match $Label } | Select-Object -First 1)
        if ($row.Count -gt 0) {
            return @($row[0].values)
        }
        return @()
    }

    function Get-CompanyAnswer {
        param($Company, [string]$Question)

        $q = $Question.ToLowerInvariant()
        $answer = ""
        $sources = @()

        if ($q -match 'debt|borrow|loan') {
            $answer = "The machine-generated checklist says: " + (($Company.pros | Where-Object { $_ -match 'debt' }) -join " ")
            $sources = @("Pros and cons")
        }
        elseif ($q -match 'valuation|(\bpe\b)|price|market cap|worth') {
            $parts = @(
                "Current price: Rs. " + $Company.price,
                "Market cap: " + (Get-RatioValue -Company $Company -Name "Market Cap"),
                "Stock P/E: " + (Get-RatioValue -Company $Company -Name "Stock P/E"),
                "ROE: " + (Get-RatioValue -Company $Company -Name "ROE")
            )
            $answer = $parts -join "; "
            $sources = @("Key ratios")
        }
        elseif ($q -match 'profit|margin|operating') {
            $opmValues = @(Get-TableValues -Table $Company.quarterly -Label '^OPM')
            if ($opmValues.Count -ge 2) {
                $answer = "Latest OPM is " + $opmValues[-1] + ", compared with " + $opmValues[-2] + " in the previous quarter."
            }
            else {
                $answer = "The latest company page does not expose enough OPM history for a comparison."
            }
            $profitChecklist = (($Company.pros | Where-Object { $_ -match 'profit|payout' }) -join " ")
            if (-not [string]::IsNullOrWhiteSpace($profitChecklist)) {
                $answer += " Checklist: " + $profitChecklist
            }
            $sources = @("Pros and cons", "Profit & Loss")
        }
        elseif ($q -match 'sales|revenue|growth') {
            $answer = "The company page's growth checklist says: " + (($Company.pros + $Company.cons) -join " ")
            $sources = @("Pros and cons")
        }
        elseif ($q -match 'peer|compare|competitor') {
            $answer = "Peer comparison is available in the company page. Open the peer table for current metrics and source links."
            $sources = @("Peer comparison")
        }
        elseif ($q -match 'risk|cons|downside|weakness') {
            $answer = "The machine-generated risk checklist says: " + ($Company.cons -join " ")
            $sources = @("Pros and cons")
        }
        elseif ($q -match 'about|business|segment|what does') {
            $answer = $Company.about
            $sources = @("Company profile")
        }
        else {
            $answer = $Company.about
            if ([string]::IsNullOrWhiteSpace($answer)) {
                $answer = "I could not extract a profile summary for this company."
            }
            $sources = @("Company profile")
        }

        if ([string]::IsNullOrWhiteSpace($answer)) {
            $answer = "No matching fact was found in the live company summary."
        }

        return [pscustomobject]@{
            answer = $answer
            sources = $sources
            suggestions = @(
                "Why did margins change?",
                "Is the company debt free?",
                "How does it compare with peers?",
                "What are the main risks?"
            )
        }
    }

function Send-JsonResponse {
    param($Context, [int]$StatusCode, $Data)

    $json = $Data | ConvertTo-Json -Depth 8
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
    $Context.Response.StatusCode = $StatusCode
    $Context.Response.ContentType = "application/json; charset=utf-8"
    $Context.Response.ContentLength64 = $bytes.Length
    $Context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
}

function Send-StaticResponse {
    param($Context, [string]$Path)

    $allowed = @{
        "/" = "index.html"
        "/index.html" = "index.html"
        "/styles.css" = "styles.css"
        "/app.js" = "app.js"
    }

    if (-not $allowed.ContainsKey($Path)) {
        $Context.Response.StatusCode = 404
        $Context.Response.Close()
        return
    }

    $file = Join-Path $Root $allowed[$Path]
    $bytes = [System.IO.File]::ReadAllBytes($file)
    $extension = [System.IO.Path]::GetExtension($file)
    $contentType = switch ($extension) {
        ".html" { "text/html; charset=utf-8" }
        ".css" { "text/css; charset=utf-8" }
        ".js" { "application/javascript; charset=utf-8" }
        default { "application/octet-stream" }
    }
    $Context.Response.StatusCode = 200
    $Context.Response.ContentType = $contentType
    $Context.Response.ContentLength64 = $bytes.Length
    $Context.Response.OutputStream.Write($bytes, 0, $bytes.Length)
}

$listener = [System.Net.HttpListener]::new()
$listener.Prefixes.Add("http://127.0.0.1:$Port/")
try {
    $listener.Start()
    Write-Host "India Market Trend Scanner running at http://127.0.0.1:$Port/"
    Write-Host "Press Ctrl+C to stop."

    while ($listener.IsListening) {
        $context = $listener.GetContext()
        try {
            $path = $context.Request.Url.AbsolutePath
            if ($path -eq "/api/scan") {
                $force = $context.Request.QueryString["refresh"] -eq "1"
                $now = Get-Date
                if ($force -or $null -eq $Cache.Data -or ($now - $Cache.Timestamp).TotalSeconds -gt $CacheSeconds) {
                    $Cache.Data = Get-ScanData
                    $Cache.Timestamp = $now
                }
                Send-JsonResponse -Context $context -StatusCode 200 -Data $Cache.Data
            }
            elseif ($path -eq "/api/company") {
                $code = $context.Request.QueryString["code"]
                if ([string]::IsNullOrWhiteSpace($code)) {
                    Send-JsonResponse -Context $context -StatusCode 400 -Data @{
                        error = "A company code is required."
                    }
                }
                else {
                    Send-JsonResponse -Context $context -StatusCode 200 -Data (Get-CachedCompanyData -Code $code)
                }
            }
            elseif ($path -eq "/api/company/chat") {
                if ($context.Request.HttpMethod -ne "POST") {
                    Send-JsonResponse -Context $context -StatusCode 405 -Data @{
                        error = "Use POST for company chat."
                    }
                }
                else {
                    $reader = [System.IO.StreamReader]::new($context.Request.InputStream, $context.Request.ContentEncoding)
                    $body = $reader.ReadToEnd()
                    $reader.Dispose()
                    $payload = $body | ConvertFrom-Json
                    $code = [string]$payload.code
                    $question = [string]$payload.question
                    if ([string]::IsNullOrWhiteSpace($code) -or [string]::IsNullOrWhiteSpace($question)) {
                        Send-JsonResponse -Context $context -StatusCode 400 -Data @{
                            error = "Company code and question are required."
                        }
                    }
                    else {
                        $company = Get-CachedCompanyData -Code $code
                        Send-JsonResponse -Context $context -StatusCode 200 -Data (Get-CompanyAnswer -Company $company -Question $question)
                    }
                }
            }
            else {
                Send-StaticResponse -Context $context -Path $path
            }
        }
        catch {
            try {
                Send-JsonResponse -Context $context -StatusCode 500 -Data @{
                    error = "The scan could not be completed."
                    detail = $_.Exception.Message
                }
            }
            catch {
                Write-Warning ("Response failed for {0}: {1}" -f $context.Request.Url.AbsolutePath, $_.Exception.Message)
            }
        }
        finally {
            $context.Response.Close()
        }
    }
}
finally {
    if ($listener.IsListening) {
        $listener.Stop()
    }
    $listener.Close()
}
