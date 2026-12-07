<?php
require '/home/newvdnet/domains/new.velocitydeveloper.net/laravel/vendor/autoload.php';
$app = require '/home/newvdnet/domains/new.velocitydeveloper.net/laravel/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();
use Illuminate\Support\Facades\DB;
$q = $argv[1];
echo json_encode(DB::select($q), JSON_UNESCAPED_UNICODE|JSON_PRETTY_PRINT), "\n";
